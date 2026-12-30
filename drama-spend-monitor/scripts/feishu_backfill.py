#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把素材消耗监测跑出来的「新起量」剧回填到飞书《漫剧分销每日剧目》的「每日端原生剧目」表。

口径（2026-12-29 用户定）：
- 表：base AEyqbPw70aJgyEsTpk4cKRjYnqI / table tblBgTEzArMeAFQY（wiki 里的「每日端原生剧目」）
- 每条新增一行：剧目新增时间 = 起量日；原剧名 = 完整剧名；备注 = "重新剪辑，$<起量当天消耗>"；
  语言 = 表内同剧名旧记录优先，查不到按剧名粗判；
  实际发布时间 = 表内同剧名最新一条已有值，查不到留空（不猜）；
  中文剧名 = 表内同剧名最新一条已有值，查不到留空（不自己翻译）
- 顺带补全：备注已填但缺上述三列的历史行，用同剧名其他记录填空，绝不覆盖已有值
- 其余列不填
- 判重：全表搜完整剧名，只要有一行同剧名且备注非空 -> 跳过（其他人已标过重复）
- 同剧名已有同日期行 -> 跳过

用法：
  python scripts/feishu_backfill.py              # 预览，不写
  python scripts/feishu_backfill.py --apply      # 真写
  python scripts/feishu_backfill.py --date 2026-12-29   # 指定日期（默认快照最新日）
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPTS)
sys.path.insert(0, SCRIPTS)

import spend_monitor as sm

BASE = "AEyqbPw70aJgyEsTpk4cKRjYnqI"
TABLE = "tblBgTEzArMeAFQY"
SNAP_DIR = os.path.join(sm.STORE, "snapshots")
TMP_DIR = os.path.join(SKILL_DIR, "tmp")


def find_node():
    import shutil
    p = shutil.which("node")
    if p:
        return p
    base = r"C:\Users\HP\.workbuddy\binaries\node\versions"
    if os.path.isdir(base):
        for d in sorted(os.listdir(base)):
            exe = os.path.join(base, d, "node.exe")
            if os.path.exists(exe):
                return exe
    raise RuntimeError("找不到 node.exe")


NODE = find_node()
LARK_RUN = r"C:\Users\HP\.workbuddy\binaries\node\cli-connector-packages\node_modules\@larksuite\cli\scripts\run.js"


def lark(*args):
    cmd = [NODE, LARK_RUN] + list(args) + ["--as", "user"]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=SKILL_DIR)
    if r.returncode != 0:
        raise RuntimeError("lark-cli 失败: %s\n%s\n%s" % (r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"raw": r.stdout}


def load_records():
    os.makedirs(TMP_DIR, exist_ok=True)
    out = lark("base", "+record-list", "--base-token", BASE, "--table-id", TABLE,
               "--format", "ndjson", "--output", "./tmp/endt_all.ndjson",
               "--overwrite")
    path = os.path.join(TMP_DIR, "endt_all.ndjson")
    if out.get("ok") is False or not os.path.exists(path):
        raise RuntimeError("读表失败: %s" % json.dumps(out, ensure_ascii=False)[:800])
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def norm(s):
    s = (s or "").strip().lower()
    for a, b in (("：", ":"), ("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'),
                 ("–", "-"), ("—", "-")):
        s = s.replace(a, b)
    return s


def normalize_acct(text):
    """账号列只允许「账号名 空格 id」一种写法。返回去掉多余空格的规范值或 None。"""
    t = " ".join((text or "").split())
    if not t:
        return None
    return t


def best_account(per_acct):
    """从 {(acct_id, acct_name): spend} 里挑出该作为「消耗账号」的唯一一条。

    用户口径（2026-12-30）：同一部剧被多个账号投过，**只填消耗最高的那个**，不并列、不重复。
    账号身份以**账号名**为准（同一账号偶尔会带不同 advertiser_id，按名字合并），
    合并后取消耗最高的那条 id 作为写法，避免同一账号写成两行。
    """
    if not per_acct:
        return None, 0.0, 0
    by_name = {}
    for (aid, anm), sp in per_acct.items():
        nm = (anm or "").strip()
        key = nm or ("id:" + str(aid))
        cur = by_name.get(key)
        if cur is None or sp > cur[0]:
            by_name[key] = (sp, aid, nm)
    name, (sp, aid, anm) = max(by_name.items(), key=lambda kv: kv[1][0])
    return sm.acct_label(aid, anm), sp, len(by_name)


def load_rising(target_date):
    """从最新快照重算「新起量」：首达 >= $0.1 的日子**正好是 target_date**。

    target_date 由默认值给出：快照里最后一个「已完整结束」的日期（最新一天还没跑完，
    金额偏低会把起量延后一天，所以不认最新一天；一天里较早跑批时就是昨天）。
    2026-12-30 用户纠正：不许用「最近 2 天内的历史达标日」当新起量——那会把几天前
    已经登记过的剧反复写成起量，金额还是老那天的（历史重复行的根因）。

    返回带 source（raw=端原生短剧级 / fission=裂变素材榜）和 acct（消耗最高的账号）的清单。
    """
    snaps = sorted(f for f in os.listdir(SNAP_DIR) if f.endswith(".json"))
    if not snaps:
        raise RuntimeError("没有快照，先跑 scripts/spend_monitor.py")
    with open(os.path.join(SNAP_DIR, snaps[-1]), encoding="utf-8") as f:
        snap = json.load(f)
    if "rows" in snap and "fission" not in snap:      # 老格式，只有裂变
        rows, players = snap["rows"], []
    else:
        rows, players = [], []
        for k in ("fission", "raw"):
            seg = snap.get(k) or {}
            rows += seg.get("rows") or []
        # 短剧级只认 raw：fission 的 playlets 与素材榜重复
        players = (snap.get("raw") or {}).get("playlets") or []
    agg = sm.agg_by_drama(rows, players)
    days = sorted({d for info in agg.values() for d in info["days"]})
    t = target_date
    earn_day = t.isoformat()
    out = []
    for info in agg.values():
        dd = info["days"]
        first_hit = next((d for d in days if dd.get(d, 0) >= 0.1), None)
        if first_hit == earn_day:
            acct_map = info.get("acct", {}).get(first_hit) or \
                info.get("acct", {}).get(max(dd, key=dd.get)) or {}
            acct, acct_spend, n_acct = best_account(acct_map)
            out.append({
                "drama": info["drama"],
                "first_day": first_hit,
                "first_spend": round(dd[first_hit], 2),
                # 分源金额（备注用）：剪辑素材榜 vs 原片短剧级
                "fis_spend": round((info.get("fis") or {}).get(first_hit, 0.0), 2),
                "raw_spend": round((info.get("rpl") or {}).get(first_hit, 0.0), 2),
                "fmt": info["fmt"],
                "videos": info["videos"],
                "source": info.get("source", "fission"),
                "acct": acct,
                "acct_spend": acct_spend,
                "n_acct": n_acct,
            })
    out.sort(key=lambda x: -x["first_spend"])
    return out


def build_remark(c):
    """备注（2026-12-30 用户最终定：template/1 = 原片，template/2 = 剪辑素材）。

    统一格式：`重新剪辑，原片，$X，（剪辑素材）$Y`
    X = 当天 template/1（原片报表）剧级消耗，Y = 当天 template/2（剪辑素材报表）剧级消耗；
    某源当天没数据显示 $0.00（不是猜，是报表里确实没有）。
    多账号时补一句「另有 N 个账号也投过」——**不再把账号名写进备注**（2026-12-30 用户：
    消耗账号别重复填写；账号列已经单独填了消耗最高的那个，备注里再写一遍就是重复）。
    """
    s = "重新剪辑，原片，$%.2f，（剪辑素材）$%.2f" % (
        c.get("raw_spend") or 0.0, c.get("fis_spend") or 0.0)
    if (c.get("n_acct") or 0) > 1:
        s += "（另有 %d 个账号也投过）" % ((c.get("n_acct") or 1) - 1)
    return s


def match_drama(a, b):
    """剧名匹配：canon_key 相等（去标点/空格），或短名(>=12字符)是长名前缀（表里存在简称写法）。"""
    ka, kb = sm.canon_key(a), sm.canon_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    return len(short) >= 12 and long.startswith(short)


def _sorted_desc(rows):
    return sorted(rows, key=lambda r: (r.get("剧目新增时间") or ""), reverse=True)


def pick_lang(drama, same_rows):
    """语言取值顺序：表内同剧名旧记录已有的 -> 剧名粗判。返回不带问号的正式选项名。"""
    for r in _sorted_desc(same_rows):
        lv = r.get("语言")
        if isinstance(lv, list) and lv:
            return str(lv[0]).strip()
        if isinstance(lv, str) and lv.strip():
            return lv.strip()
    return (sm.guess_lang(drama) or "").rstrip("?").strip()


def pick_publish_time(same_rows):
    """实际发布时间：沿用表内同剧名最新一条有值的记录；查不到留空，不猜。"""
    cand = [r for r in same_rows if r.get("实际发布时间")]
    if not cand:
        return None
    v = _sorted_desc(cand)[0]["实际发布时间"]
    if isinstance(v, str):
        return v.strip() or None
    return v


def clean_cn_name(v):
    """清掉 "A,A" 这类自我重复（表里有人填重过）。"""
    v = (v or "").strip()
    if not v:
        return ""
    for sep in (",", "，", "、", ";", "；"):
        parts = [x.strip() for x in v.split(sep) if x.strip()]
        if len(parts) > 1 and len(set(parts)) == 1:
            return parts[0]
    return v


def pick_cn_name(same_rows):
    """中文剧名：沿用表内同剧名最新一条有值的记录；查不到留空。"""
    cand = [r for r in same_rows if (r.get("中文剧名") or "").strip()]
    if not cand:
        return None
    return clean_cn_name(_sorted_desc(cand)[0]["中文剧名"]) or None


def scan_missing(table_rows):
    """备注已写(重新剪辑等)但缺「语言 / 实际发布时间 / 中文剧名 / 消耗账号」的行，
    用同剧名其他记录补；只填空，绝不覆盖已有值。

    2026-12-30 用户纠正后的口径：
    - 旧行**保留**，该补的列照补（语言/发布时间/中文剧名）——补全不是重复填写；
    - 但「消耗账号」只给**日期最新的那一行**填，旧行不填账号（账号属于当次起量，旧行不重复挂）；
    - 备注完全不动。
    """
    out = []
    for r in table_rows:
        if not (r.get("备注") or "").strip():
            continue
        others = [x for x in table_rows if x["record_id"] != r["record_id"]
                  and match_drama(x.get("原剧名"), r.get("原剧名"))]
        same_all = others + [r]
        newest = max(same_all, key=lambda x: (x.get("剧目新增时间") or "", x["record_id"]))
        is_newest = newest["record_id"] == r["record_id"]
        need = {}
        if not r.get("实际发布时间"):
            v = pick_publish_time(others)
            if v:
                need["实际发布时间"] = v
        if not r.get("语言"):
            lv = pick_lang(r.get("原剧名"), others)
            if lv:
                need["语言"] = [lv]
        if not (r.get("中文剧名") or "").strip():
            cn = pick_cn_name(others)
            if cn:
                need["中文剧名"] = cn
        if is_newest and not (r.get("消耗账号") or "").strip():
            ac = pick_account_text(others)
            if ac:
                need["消耗账号"] = ac
        if need:
            out.append({"record_id": r["record_id"],
                        "原剧名": r.get("原剧名"),
                        "备注": r.get("备注"),
                        **need,
                        "_date": (r.get("剧目新增时间") or "")[:10]})
    return out


def pick_account_text(same_rows):
    """消耗账号：沿用表内同剧名最新一条已有值（只取一个，不拼接）；
    查不到留空（监测报表里不按剧给账号，短剧级那份才给，补历史行时不硬猜）。"""
    cand = [r for r in same_rows if normalize_acct(r.get("消耗账号"))]
    if not cand:
        return None
    return normalize_acct(_sorted_desc(cand)[0]["消耗账号"])


def build_plan(rising, table_rows):
    """逐条判：新增 / 跳过。返回 (to_create, skipped)"""
    idx = {}
    for r in table_rows:
        idx.setdefault(sm.canon_key(r.get("原剧名")), []).append(r)
    # 同剧名记录按登记日倒序，取最近一条的值
    for k in idx:
        idx[k].sort(key=lambda r: (r.get("剧目新增时间") or ""), reverse=True)

    to_create, skipped = [], []
    for c in rising:
        key = sm.canon_key(c["drama"])
        same = idx.get(key, [])
        if not same:  # 表里可能是简称，模糊兜底
            same = [r for r in table_rows if match_drama(r.get("原剧名"), c["drama"])]
        noted = [r for r in same if (r.get("备注") or "").strip()]
        if noted:
            skipped.append((c, "重复：表内已有备注「%s」（%s）" %
                            (noted[0]["备注"].strip(), (noted[0].get("剧目新增时间") or "")[:10])))
            continue
        same_day = [r for r in same if (r.get("剧目新增时间") or "")[:10] == c["first_day"]]
        if same_day:
            skipped.append((c, "重复：表内已有同日期未备注行 %s" % same_day[0]["record_id"]))
            continue
        rec = {
            "剧目新增时间": c["first_day"] + "T00:00:00+08:00",
            "原剧名": c["drama"],
            "备注": build_remark(c),
            "语言": pick_lang(c["drama"], same),
            "实际发布时间": pick_publish_time(same),
            "中文剧名": pick_cn_name(same),
            "_date": c["first_day"],
            "_spend": c["first_spend"],
            "_source": c.get("source"),
        }
        if c.get("acct"):
            acct_used = {(r.get("消耗账号") or "").strip()
                         for r in same if (r.get("消耗账号") or "").strip()}
            if c["acct"] not in acct_used:   # 同剧名已填过同一账号就不重复写
                rec["消耗账号"] = c["acct"]       # 「账号名 id」，用户 2026-12-30 定
        to_create.append(rec)
    return to_create, skipped


def default_earn_day(snap):
    """快照里最后一个「已完整结束」的日期。

    最新那一天还没跑完（17:00 抓的当天数据只有半天），金额偏低会让「首次达标日」
    错误地落到今天；而隔天再看又会落到昨天，同一部剧就被写成两行。
    所以新起量只认最后一个完整日 = 快照倒数第二天（快照只有一天数据时退回那一天）。
    """
    days = set()
    for k in ("fission", "raw"):
        for r in ((snap.get(k) or {}).get("rows") or []):
            if r.get("day"):
                days.add(r["day"])
    for p in ((snap.get("raw") or {}).get("playlets") or []):
        if p.get("day"):
            days.add(p["day"])
    days = sorted(days)
    if not days:
        raise RuntimeError("快照里没有日期数据")
    return dt.date.fromisoformat(days[-2] if len(days) > 1 else days[-1])


def build_dedupe_plan(table_rows):
    """同一部剧有多行备注时，只保留日期最新那一行的「备注 + 消耗账号」，
    其余旧行**只清空这两个单元格，行本身保留**。

    用户口径（2026-12-30 修正，别再做错）：旧剧的行不能删——中文剧名、语言、发布时间、
    素材库目录、剪辑人员这些都还有用；只是旧行不要再挂着重复的「重新剪辑」备注和账号。
    一行都没有重复的剧、只有一行备注的剧，绝不动；其他列一律不碰。
    """
    groups = {}
    for r in table_rows:
        k = sm.canon_key(r.get("原剧名"))
        if not k:
            continue
        groups.setdefault(k, []).append(r)
    plan = []
    for k, v in groups.items():
        noted = [x for x in v if (x.get("备注") or "").strip()]
        if len(noted) < 2:
            continue
        noted.sort(key=lambda x: ((x.get("剧目新增时间") or ""), x["record_id"]), reverse=True)
        keep, olds = noted[0], noted[1:]
        plan.append({
            "drama": keep.get("原剧名"),
            "keep": {"id": keep["record_id"],
                     "date": (keep.get("剧目新增时间") or "")[:10],
                     "remark": keep.get("备注")},
            "olds": [{"id": o["record_id"],
                      "date": (o.get("剧目新增时间") or "")[:10],
                      "remark": o.get("备注"),
                      "acct": o.get("消耗账号"),
                      # 只清有值的，避免无关写入
                      "clear": [f for f, val in (("备注", o.get("备注")),
                                                 ("消耗账号", o.get("消耗账号")))
                                if (val or "").strip()]} for o in olds],
        })
    plan.sort(key=lambda x: x["drama"] or "")
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="监测日期 YYYY-MM-DD（快照用哪天），默认快照最新日")
    ap.add_argument("--earn-day", help="认定起量的那一天，默认快照里最后一个完整日（通常是昨天）")
    ap.add_argument("--apply", action="store_true", help="真写（默认只预览）")
    args = ap.parse_args()

    snap_day = args.date or sorted(
        f for f in os.listdir(SNAP_DIR) if f.endswith(".json"))[-1][:-5]
    with open(os.path.join(SNAP_DIR, snap_day + ".json"), encoding="utf-8") as f:
        snap = json.load(f)
    if args.earn_day:
        target = dt.date.fromisoformat(args.earn_day)
    else:
        target = default_earn_day(snap)

    print("监测日:", snap_day, " 起量认定日:", target.isoformat())
    rising = load_rising(target)
    print("\n【监测新起量】%d 部：" % len(rising))
    for c in rising:
        print("  %s | 起量日 %s | 当天消耗 $%.2f | %d 条" %
              (c["drama"], c["first_day"], c["first_spend"], c["videos"]))

    table_rows = load_records()
    print("\n表内记录数:", len(table_rows))
    to_create, skipped = build_plan(rising, table_rows)
    to_fill = scan_missing(table_rows)
    to_dedupe = build_dedupe_plan(table_rows)

    print("\n【待新增】%d 条：" % len(to_create))
    for c in to_create:
        print("  日期=%s | 语言=%s | 发布=%s | 中文=%s | 账号=%s | 原剧名=%s | 备注=%s" %
              (c["_date"], c.get("语言") or "-", c.get("实际发布时间") or "-",
               c.get("中文剧名") or "-", c.get("消耗账号") or "-",
               c["原剧名"], c["备注"]))
    print("\n【跳过】%d 条：" % len(skipped))
    for c, why in skipped:
        print("  %s  -> %s" % (c["drama"], why))
    print("\n【待补全】备注已写但缺列的历史行 %d 条：" % len(to_fill))
    for f in to_fill:
        bits = []
        if f.get("语言"):
            bits.append("语言=%s" % f["语言"][0])
        if f.get("实际发布时间"):
            bits.append("发布=%s" % f["实际发布时间"])
        if f.get("中文剧名"):
            bits.append("中文=%s" % f["中文剧名"])
        if f.get("消耗账号"):
            bits.append("账号=%s" % f["消耗账号"])
        print("  %s | %s | 备注=%s | 补 %s" %
              (f["_date"], f["原剧名"], f["备注"], "  ".join(bits)))
    if not to_fill:
        print("  （无）")
    print("\n【待清空】同剧名重复备注的旧行 %d 部（行保留，只清备注+消耗账号）：" % len(to_dedupe))
    for p in to_dedupe:
        print("  %s | 留 %s(%s) | 清空 %s" % (
            p["drama"], p["keep"]["date"], p["keep"]["id"],
            ", ".join("%s(%s)：%s" % (d["date"], d["id"], "、".join(d["clear"]))
                      for d in p["olds"])))
    if not to_dedupe:
        print("  （无）")

    if not args.apply or (not to_create and not to_fill and not to_dedupe):
        print("\n（预览模式，未写入；加 --apply 才真写）")
        return

    records = []
    for c in to_create:
        rec = {
            "剧目新增时间": c["剧目新增时间"],
            "原剧名": c["原剧名"],
            "备注": c["备注"],
        }
        if c.get("语言"):
            rec["语言"] = [c["语言"]]
        if c.get("实际发布时间"):
            rec["实际发布时间"] = c["实际发布时间"]
        if c.get("中文剧名"):
            rec["中文剧名"] = c["中文剧名"]
        if c.get("消耗账号"):
            rec["消耗账号"] = c["消耗账号"]
        records.append(rec)
    res = {"ok": True, "skipped": "无新增"}
    if records:
        payload = {"create_records": records}
        pfile = os.path.join(TMP_DIR, "create_payload.json")
        with open(pfile, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        res = lark("base", "+record-batch-create", "--base-token", BASE,
                   "--table-id", TABLE, "--json", "@./tmp/create_payload.json")
        print("\n新增写入结果:", json.dumps(res, ensure_ascii=False)[:1500])
        if not res.get("ok"):
            raise SystemExit("新增写入失败")

    # 先把旧行的重复备注/账号清空（行保留），再补全——补全只补最新那行，顺序不能反
    if to_dedupe:
        upd0 = {"update_records": {}}
        for p in to_dedupe:
            for o in p["olds"]:
                if not o["clear"]:
                    continue
                upd0["update_records"][o["id"]] = {f: None for f in o["clear"]}
        if upd0["update_records"]:
            with open(os.path.join(TMP_DIR, "clear_payload.json"), "w", encoding="utf-8") as f:
                json.dump(upd0, f, ensure_ascii=False, indent=1)
            res0 = lark("base", "+record-batch-update", "--base-token", BASE,
                        "--table-id", TABLE, "--json", "@./tmp/clear_payload.json")
            print("\n旧行清空结果:", json.dumps(res0, ensure_ascii=False)[:800])
            if not res0.get("ok"):
                raise SystemExit("清空旧行重复备注/账号失败")

    if to_fill:
        upd = {"update_records": {}}
        for f in to_fill:
            rec = {}
            for k in ("语言", "实际发布时间", "中文剧名", "消耗账号"):
                if k in f:
                    rec[k] = f[k]
            if rec:
                upd["update_records"][f["record_id"]] = rec
        pfile2 = os.path.join(TMP_DIR, "fill_payload.json")
        with open(pfile2, "w", encoding="utf-8") as f:
            json.dump(upd, f, ensure_ascii=False, indent=1)
        res2 = lark("base", "+record-batch-update", "--base-token", BASE,
                    "--table-id", TABLE, "--json", "@./tmp/fill_payload.json")
        print("\n补全写入结果:", json.dumps(res2, ensure_ascii=False)[:1500])
        if not res2.get("ok"):
            raise SystemExit("补全写入失败")

    # 回读验证
    after = load_records()
    print("\n【回读验证】:")
    ok = 0
    for c in to_create:
        hits = [r for r in after
                if sm.canon_key(r.get("原剧名")) == sm.canon_key(c["原剧名"])
                and (r.get("剧目新增时间") or "")[:10] == c["_date"]
                and (r.get("备注") or "").strip() == c["备注"]]
        acct_ok = (not c.get("消耗账号")) or any(
            (h.get("消耗账号") or "").strip() == c["消耗账号"] for h in hits)
        if hits and acct_ok:
            ok += 1
            print("  OK  %s | %s | %s | 账号=%s | %s" %
                  (c["_date"], c["原剧名"], c["备注"],
                   (hits[0].get("消耗账号") or "-"), hits[0]["record_id"]))
        else:
            print("  FAIL %s | %s%s" % (c["_date"], c["原剧名"],
                                        "" if hits else "（未查到记录）"))
    print("  新增验证 %d/%d" % (ok, len(to_create)))

    ok2 = 0
    for f in to_fill:
        hit = next((r for r in after if r["record_id"] == f["record_id"]), None)
        good = bool(hit)
        if good and "语言" in f:
            good = (hit.get("语言") or [""])[0] == f["语言"][0]
        if good and "实际发布时间" in f:
            good = (hit.get("实际发布时间") or "")[:19] == f["实际发布时间"][:19]
        if good and "中文剧名" in f:
            good = (hit.get("中文剧名") or "").strip() == f["中文剧名"].strip()
        if good and "消耗账号" in f:
            good = (hit.get("消耗账号") or "").strip() == f["消耗账号"].strip()
        if good:
            ok2 += 1
        else:
            print("  FILL FAIL", f["record_id"], f["原剧名"])
    print("  补全验证 %d/%d" % (ok2, len(to_fill)))

    if to_dedupe:
        idx = {r["record_id"]: r for r in after}
        need = [(o["id"], f) for p in to_dedupe for o in p["olds"] for f in o["clear"]]
        bad = [(i, f) for i, f in need
               if i in idx and (idx[i].get(f) or "").strip()]
        keep_ok = all(p["keep"]["id"] in idx for p in to_dedupe)
        print("  清空验证 %d/%d | 保留行仍在: %s" %
              (len(need) - len(bad), len(need), "是" if keep_ok else "否"))
        rows_kept = all(i in idx for p in to_dedupe for o in p["olds"] for i in [o["id"]])
        print("  旧行保留 %d/%d" % (
            sum(1 for p in to_dedupe for o in p["olds"] if o["id"] in idx),
            sum(1 for p in to_dedupe for o in p["olds"])))
        if bad or not keep_ok or not rows_kept:
            raise SystemExit("清空失败: %s" % (bad,))
        again = build_dedupe_plan(after)
        print("  复查重复备注组:", len(again))
        if again:
            raise SystemExit("仍有重复备注，需人工复核")


if __name__ == "__main__":
    main()
