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


def audit(cfg_path):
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
    # ② 配音排布重叠 / 末句超片长
    ov, over = 0, 0.0
    sp = os.path.join(os.path.dirname(cfg_path), "schedule_dubbed.json")
    if os.path.exists(sp):
        try:
            sch = sorted(json.load(open(sp, encoding="utf-8")).get("sched", []),
                         key=lambda x: x.get("start", 0))
            for i in range(len(sch) - 1):
                if sch[i].get("end", 0) > sch[i + 1].get("start", 0) + 0.06:
                    ov += 1
            if sch and sch[-1].get("end", 0) > sec + 0.30:
                over = sch[-1]["end"] - sec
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
    if ov:
        warns.append(f"重叠{ov}")
    if over > 0:
        warns.append(f"末句超{over:.1f}s")
    name = os.path.basename(os.path.dirname(cfg_path))
    tag = name if len(name) <= 6 else name[:24]
    return dict(ep=tag, sec=sec, lines=len(lines), voices=dict(vc), hmax=hmax, avg=avg,
                dens=dens, big=big, warns=warns,
                seq=[(l.get("zh"), l["voice"]) for l in lines])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-root", required=True, help="批次目录（下含 workdir/<lang>/<ep>/config.resolved.json）")
    ap.add_argument("--lang", default="th")
    a = ap.parse_args()
    # 兼容两种 workdir 结构：workdir/<lang>/<ep>/ 与扁平 workdir/<tag>/
    pat = os.path.join(a.work_root, "workdir", a.lang, "*", "config.resolved.json")
    files = sorted(glob.glob(pat))
    if not files:
        pat = os.path.join(a.work_root, "workdir", "*", "config.resolved.json")
        files = sorted(glob.glob(pat))
    if not files:
        raise SystemExit(f"没找到 config.resolved.json: {pat}")
    rows = [audit(f) for f in files]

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

    w = max(4, max(len(r["ep"]) for r in rows))
    print(f'{"条":<{w}}{"时长":>7}{"台词":>5}  {"音色":<30}{"糊":>7}{"框高":>7}{"密度":>7}  异常')
    bad = 0
    for r in rows:
        flag = "  ⚠ " + ",".join(r["warns"]) if r["warns"] else ""
        if r["warns"]:
            bad += 1
        print(f'{r["ep"]:<{w}}{r["sec"]:>7.1f}{r["lines"]:>5}  {str(r["voices"]):<30}'
              f'{r["avg"]:>6.1f}%{r["hmax"]:>6}px{r["dens"]:>7.2f}{flag}')
    multi = sum(1 for r in rows if len(r["voices"]) > 1)
    print(f'\n合计 {len(rows)} 条：异常 {bad}、多音色 {multi}/{len(rows)}、'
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
    if bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
