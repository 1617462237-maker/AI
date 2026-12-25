# -*- coding: utf-8 -*-
"""飞书增量扫描 + 剧级台账 + 收工对账  —— 端原生skill 专用

解决 2026-12-25 暴露的问题：飞书随时被补录（某天上午一次补进 26 行），单次扫描会漏；
且「剧目新增时间」是剧目上架日期、不是行写入时间，不能当判据。

判据（用户 2026-12-24 定、2026-12-25 复确认）：
    易创素材库目录 有值  → 易创有素材
    易投素材库目录 有值  → 已交付过（不再碰）
    易创有 + 易投空      → 该剪
    易创空                → 缺素材（每次复扫，有值转可剪）

状态机（ledger.json 每剧一行）：
    缺素材 → 可剪 → 在剪 → 已交付

两种"新增"信号（不看 剧目新增时间）：
    1) 出现新的 record_id
    2) 已有 record_id 的「易创素材库目录」从空变有值

用法：
    python scan_feishu.py                     # 扫一轮，写 pending.json + 对账报告
    python scan_feishu.py --reconcile-only    # 只对账（不重新 dump，用上次快照）
    python scan_feishu.py --watch 7200 --interval 600   # 守候扫描：有新增可剪就退出并打印 FOUND=N
"""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import feishu_fill  # noqa: E402

W = feishu_fill.CWD                      # 工作目录（含 dump_feishu.py）
SNAP = os.path.join(W, "feishu_snapshot.json")
LEDGER = os.path.join(W, "ledger.json")
PENDING = os.path.join(W, "pending.json")
REPORT = os.path.join(W, "scan_report.txt")


def now():
    return time.strftime("%Y-%m-%d %H:%M")


def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def save(path, obj):
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def dump_feishu():
    """dump_feishu.py 会拉全表 → feishu_map.json"""
    subprocess.run([sys.executable, "dump_feishu.py"], capture_output=True, text=True, timeout=600, cwd=W)
    return load(os.path.join(W, "feishu_map.json"), [])


def row_state(r):
    """兼容两种输入：飞书原始行（中文列名）或扫描后的精简记录（yc/yt）"""
    yc = (r.get("yc") if "yc" in r else r.get("易创素材库目录")) or ""
    yt = (r.get("yt") if "yt" in r else r.get("易投素材库目录")) or ""
    yc, yt = yc.strip(), yt.strip()
    if yt:
        return "已交付"
    if yc:
        return "可剪"
    return "缺素材"


def scan(do_dump=True, log=print):
    fm = dump_feishu() if do_dump else load(os.path.join(W, "feishu_map.json"), [])
    prev = load(SNAP, {}).get("records", {})
    ledger = load(LEDGER, {})
    cur, new_ids, filled = {}, [], []
    for r in fm:
        rid = r.get("record_id") or ""
        title = (r.get("原剧名") or "").strip()
        if not rid or not title:
            continue
        rec = {"title": title, "cn": (r.get("中文剧名") or "").strip(),
               "note": (r.get("备注") or "").strip(),
               "yc": (r.get("易创素材库目录") or "").strip(),
               "yt": (r.get("易投素材库目录") or "").strip(),
               "lang_raw": r.get("语言")}
        cur[rid] = rec
        p = prev.get(rid)
        if p is None:
            new_ids.append(rid)
        elif not p.get("yc") and rec["yc"]:
            filled.append(rid)

    # 台账更新
    fresh = []
    def lkey(rid, rec):
        return (rec["title"] + " #recut:" + rid[:6]) if "重新剪辑" in (rec.get("note") or "") else rec["title"]

    for rid, rec in cur.items():
        title = rec["title"]
        st = row_state(rec)
        ent = ledger.get(lkey(rid, rec)) or {"first_seen": now(), "state": "缺素材", "title": title}
        ent.update({"record_id": rid, "cn": rec["cn"], "state": st, "last_scan": now()})
        if st in ("可剪", "缺素材") and ent.get("state") != st:
            ent["last_change"] = now()
        # 已交付的：清掉在剪标记
        if st == "已交付":
            ent["delivered_at"] = ent.get("delivered_at") or now()
        ledger[lkey(rid, rec)] = ent
        if rid in new_ids or rid in filled:
            fresh.append({"record_id": rid, "title": title, "state": st,
                          "kind": "新行" if rid in new_ids else "易创刚填"})

    save(SNAP, {"ts": now(), "records": cur})
    save(LEDGER, ledger)

    # 待剪：可剪 且 台账里没有在剪任务
    pending = []
    for rid, rec in cur.items():
        if row_state(rec) != "可剪":
            continue
        ent = ledger.get(lkey(rid, rec)) or {}
        if ent.get("taskId") or ent.get("state") == "在剪":
            continue
        pending.append({"record_id": rid, "title": rec["title"], "cn": rec["cn"],
                        "yc": rec["yc"], "lang_raw": rec["lang_raw"],
                        "recut": "重新剪辑" in (rec.get("note") or "")})

    save(PENDING, pending)

    # 同一剧名出现多行 = 「表里第二次出现」→ 列为重剪候选（默认不自动剪，先报给用户）
    from collections import Counter
    cnt = Counter(rec["title"] for rec in cur.values())
    recut = []
    for rid, rec in cur.items():
        if cnt[rec["title"]] > 1:
            recut.append({"title": rec["title"], "record_id": rid,
                          "yc": rec["yc"], "yt": rec["yt"], "rows": cnt[rec["title"]]})
    save(os.path.join(W, "pending_recut.json"), recut)

    # 对账：飞书当前「可剪 + 在剪」但未交付
    undelivered = []
    for rid, rec in cur.items():
        if row_state(rec) == "可剪":
            ent = ledger.get(lkey(rid, rec)) or {}
            undelivered.append((rec["title"], "在剪" if ent.get("taskId") else "待剪"))
    miss = [(t, e.get("cn", "")) for t, e in ledger.items()
            if e.get("state") == "缺素材" and any(r["title"] == t for r in cur.values())]

    lines = ["[%s] 飞书全表 %d 行 | 新增行 %d | 易创刚填 %d" % (now(), len(cur), len(new_ids), len(filled)),
             "  本轮待剪 %d 部；未交付存量 %d 部（待剪 %d / 在剪 %d）" % (
                 len(pending), len(undelivered),
                 sum(1 for _, s in undelivered if s == "待剪"), sum(1 for _, s in undelivered if s == "在剪")),
             "  缺素材 %d 部（每轮复扫）" % len(miss)]
    if recut:
        lines.append("  重复出现（重剪候选，需人工确认）%d 条：" % len(recut))
        for r in recut[:10]:
            lines.append("    ? %s（%d 行）" % (r["title"][:56], r["rows"]))
    if fresh:
        lines.append("  本轮新增/变化：")
        for f in fresh[:40]:
            lines.append("    - [%s] %s → %s" % (f["kind"], f["title"][:60], f["state"]))
    if pending:
        lines.append("  待剪清单：")
        for p in pending[:40]:
            lines.append("    · %s" % p["title"][:60])
    txt = "\n".join(lines)
    open(REPORT, "w", encoding="utf-8").write(txt + "\n")
    log(txt)
    return {"pending": pending, "fresh": fresh, "undelivered": undelivered, "missing": miss, "total": len(cur)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reconcile-only", action="store_true")
    ap.add_argument("--watch", type=int, default=0, help="守候扫描秒数（有新增可剪就提前退出）")
    ap.add_argument("--interval", type=int, default=600)
    a = ap.parse_args()

    def log(m):
        print(m, flush=True)

    if a.reconcile_only:
        scan(do_dump=False, log=log)
        return
    r = scan(do_dump=True, log=log)
    if not a.watch:
        return
    end = time.time() + a.watch
    quiet = 0
    while time.time() < end:
        time.sleep(a.interval)
        r2 = scan(do_dump=True, log=lambda m: None)
        log("[%s] 守候扫描：新增变化 %d，待剪 %d" % (now(), len(r2["fresh"]), len(r2["pending"])))
        if r2["fresh"] and r2["pending"]:
            log("FOUND=%d" % len(r2["pending"]))
            return
        quiet = quiet + 1 if not r2["fresh"] else 0
        if quiet >= 3:
            log("连续 3 轮无新增，守候结束")
            return
    log("守候超时结束")


if __name__ == "__main__":
    main()
