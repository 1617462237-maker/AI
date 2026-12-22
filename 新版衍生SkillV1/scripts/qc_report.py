# -*- coding: utf-8 -*-
"""批次质量报告：一次列出所有条目的台词数、音色分布、打码面积、字幕框高度、语速，
自动标出异常项。批量跑完先跑这个，再决定抽哪条看。

用法：
  python qc_report.py --work-root <批次目录>          # 默认扫 workdir/th
  python qc_report.py --work-root <批次> --lang id

判定阈值（超过即标 ⚠）：
  字幕框高度 > 140px       —— 多行 union 被当一句字幕（会糊半屏）
  单区面积 > 8% 画面       —— 打码块过大
  平均模糊 > 10% 画面      —— 整体糊得太多
  台词密度 < 0.25 句/秒    —— 疑似漏句（长条字幕/花字 OCR 失败）
  台词含声明文本           —— 底部"本故事纯属虚构…"被当台词配音（2026-12-19）
  排布重叠 / 末句超片长    —— 配音声音叠加 / 被裁掉（2026-12-19）
  同源同台词音色不一致     —— 音色串片/双语漂移（2026-12-19）
"""
import argparse, collections, glob, json, os, sys

SUB_MAX_H = 140   # 两行字幕正常 110~130px，三行以上才算异常
AREA_MAX = 8.0
BLUR_MAX = 10.0
DENSITY_MIN = 0.25
FPS = 25.0
BAN_CLAIM = ("本故事纯属虚构", "内容由AI生成", "热门短剧", "请勿模仿", "剧情虚构", "如有雷同")


def audit(cfg_path, check_schedule=True):
    d = json.load(open(cfg_path, encoding="utf-8"))
    n = d.get("total_frames") or 1
    sec = n / FPS
    lines = d.get("lines", [])
    vc = collections.Counter(l["voice"] for l in lines)
    subs = [r for r in d.get("blur_regions", []) if r.get("note", "").startswith("字幕")]
    hmax = max((r["y1"] - r["y0"]) for r in subs) if subs else 0
    area = 0.0
    big = []
    for r in d.get("blur_regions", []):
        f0, f1 = int(r.get("from", 0)), int(r.get("to", n - 1))
        a = max(0, r["x1"] - r["x0"]) * max(0, r["y1"] - r["y0"])
        area += a * max(0, f1 - f0 + 1)
        if a / (720 * 1280) * 100 > AREA_MAX:
            big.append((r.get("note", "")[:16], round(a / (720 * 1280) * 100, 1)))
    avg = area / (n * 720 * 1280) * 100
    dens = len(lines) / sec if sec else 0

    # ① 台词混入声明/贴片文本
    claim = [l for l in lines if any(k in (l.get("zh") or "") for k in BAN_CLAIM)]
    # ②b 重复句 / 整句+半句重复（卡拉OK分行字幕遗留）
    zh_list = [l.get("zh") or "" for l in lines]
    dup = 0
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            a_, b_ = lines[i], lines[j]
            if (a_.get("zh") == b_.get("zh") and a_.get("f0") == b_.get("f0")):
                dup += 1
                continue
            if (a_.get("f0", 0) <= b_.get("f1", 0) and b_.get("f0", 0) <= a_.get("f1", 0)):
                ta, tb = (a_.get("zh") or ""), (b_.get("zh") or "")
                if ta and tb and ta != tb and (tb in ta or ta in tb):
                    dup += 1
    # ② 配音排布重叠 / 末句超片长 / 配音截断
    ov, over = 0, 0.0
    trunc = sev_trunc = 0
    sp = os.path.join(os.path.dirname(cfg_path), "schedule_dubbed.json")
    if check_schedule and os.path.exists(sp):
        try:
            sch = sorted(json.load(open(sp, encoding="utf-8")).get("sched", []),
                         key=lambda x: x.get("start", 0))
            for i in range(len(sch) - 1):
                if sch[i].get("end", 0) > sch[i + 1].get("start", 0) + 0.06:
                    ov += 1
            if sch and sch[-1].get("end", 0) > sec + 0.30:
                over = sch[-1]["end"] - sec
            # 配音截断（2026-12-19 新增）：schedule 里带 truncated/trunc_ratio；
            # 砍掉 ≥15% 时长记严重（硬缺陷），其余只提示
            trunc = sum(1 for x in sch if x.get("truncated"))
            sev_trunc = sum(1 for x in sch if x.get("truncated")
                            and float(x.get("trunc_ratio", 0)) >= 0.15)
        except Exception:
            pass
    # 渲染层（合成后才有 layers/meta.json）：CTA 截断 = 硬缺陷；字幕截断 = 提示
    cta_trunc = sub_trunc = 0
    lm = os.path.join(os.path.dirname(cfg_path), "layers", "meta.json")
    if os.path.exists(lm):
        try:
            mj = json.load(open(lm, encoding="utf-8"))
            cta_trunc = 1 if ((mj.get("meta") or {}).get("cta") or {}).get("truncated") else 0
            sub_trunc = sum(1 for x in mj.get("sched", []) if x.get("truncated"))
        except Exception:
            pass

    warns = []
    if hmax > SUB_MAX_H:
        warns.append(f"字幕框{hmax}px")
    if avg > BLUR_MAX:
        warns.append(f"糊{avg:.0f}%")
    if big:
        warns.append(f"大区{len(big)}")
    if dens < DENSITY_MIN:
        warns.append(f"密度{dens:.2f}")
    if claim:
        warns.append(f"台词含声明{len(claim)}")
    if dup:
        warns.append(f"重复句{dup}")
    if ov:
        warns.append(f"重叠{ov}")
    if over > 0:
        warns.append(f"末句超{over:.1f}s")
    if cta_trunc:
        warns.append("CTA截断")
    if sub_trunc:
        warns.append(f"字幕截断{sub_trunc}")
    if trunc:
        warns.append(f"配音截断{trunc}句")
    if sev_trunc:
        warns.append(f"严重截断{sev_trunc}")
    name = os.path.basename(os.path.dirname(cfg_path))
    tag = name if len(name) <= 6 else name[:24]
    HARD_PREFIX = ("台词含声明", "重复句", "重叠", "末句超", "字幕框", "音色与同源不一致", "CTA截断", "严重截断")
    hard = any(w.startswith(HARD_PREFIX) for w in warns)
    return dict(ep=tag, sec=sec, lines=len(lines), voices=dict(vc), hmax=hmax, avg=avg,
                dens=dens, big=big, warns=warns, hard=hard,
                seq=[(l.get("zh"), l["voice"]) for l in lines])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-root", required=True, help="批次目录（下含 workdir/<lang>/<ep>/config.resolved.json）")
    ap.add_argument("--lang", default="th")
    ap.add_argument("--no-schedule", action="store_true", help="合成前质检：跳过 schedule 相关检查")
    a = ap.parse_args()
    # 兼容两种 workdir 结构：workdir/<lang>/<ep>/ 与扁平 workdir/<tag>/
    # 合成前只有 config.json（prepare 产物），合成后是 config.resolved.json —— 两者都认
    def collect(base_pat):
        # 跨模式全局去重：每个目录只保留一条，优先 config.resolved.json
        seen = {}
        for pat in base_pat:
            for f in sorted(glob.glob(pat)):
                d = os.path.dirname(f)
                base = os.path.basename(f)
                if base == "config.json" and d in seen:
                    continue
                if base == "config.resolved.json":
                    seen[d] = f
                else:
                    seen.setdefault(d, f)
        return sorted(seen.values())

    files = collect([os.path.join(a.work_root, "workdir", a.lang, "*", "config*.json")])
    if not files:
        files = collect([os.path.join(a.work_root, "workdir", "*", "config*.json")])
    if not files:
        files = collect([os.path.join(a.work_root, "workdir", "*", "*", "config*.json")])
    if not files:
        raise SystemExit(f"没找到 config.json/config.resolved.json: {a.work_root}/workdir")
    rows = [audit(f, check_schedule=not a.no_schedule) for f in files]

    # ③ 同源多语言/多条音色序列必须一致（防音色串片/漂移）
    groups = {}
    for r in rows:
        key = tuple(x[0] for x in r["seq"])
        if len(key) >= 2:
            groups.setdefault(key, []).append(r)
    mism = []
    for k, rs in groups.items():
        if len(rs) < 2:
            continue
        base = [x[1] for x in rs[0]["seq"]]
        for r in rs[1:]:
            if [x[1] for x in r["seq"]] != base:
                mism.append((rs[0]["ep"], r["ep"]))
                r["warns"].append("音色与同源不一致")
                r["hard"] = True

    w = max(4, max(len(r["ep"]) for r in rows))
    print(f'{"条":<{w}}{"时长":>7}{"台词":>5}  {"音色":<30}{"糊":>7}{"框高":>7}{"密度":>7}  异常')
    bad = hard_bad = 0
    for r in rows:
        flag = "  ⚠ " + ",".join(r["warns"]) if r["warns"] else ""
        if r["warns"]:
            bad += 1
        if r["hard"]:
            hard_bad += 1
        print(f'{r["ep"]:<{w}}{r["sec"]:>7.1f}{r["lines"]:>5}  {str(r["voices"]):<30}'
              f'{r["avg"]:>6.1f}%{r["hmax"]:>6}px{r["dens"]:>7.2f}{flag}')
    multi = sum(1 for r in rows if len(r["voices"]) > 1)
    print(f'\n合计 {len(rows)} 条：异常 {bad}（硬缺陷 {hard_bad}）、多音色 {multi}/{len(rows)}、'
          f'平均台词 {sum(r["lines"] for r in rows)/len(rows):.0f} 句、'
          f'平均糊 {sum(r["avg"] for r in rows)/len(rows):.1f}%')
    if mism:
        print("同源音色不一致（同台词序列但音色不同）:")
        for x in mism[:10]:
            print("  ", x)
    big_rows = [(r["ep"], r["big"]) for r in rows if r["big"]]
    if big_rows:
        print("大面积打码区（确认是不是剧情道具文字）：")
        for ep, bl in big_rows:
            print(f"  {ep}: " + "; ".join(f"{t} {p}%" for t, p in bl))
    if hard_bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
