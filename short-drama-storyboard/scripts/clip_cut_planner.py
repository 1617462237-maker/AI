#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集末卡点与单集时长红线规划（门禁型，0/1）。

依据 2026-09 口径：真人剧单集 ≤3 分钟（180s），建议 1 分 30 秒左右。
用法：
  python clip_cut_planner.py --input 分镜脚本.md [--episode-total 90]
  python clip_cut_planner.py --self-test
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

RED_LINE = 180.0
SUGGEST = 90.0
LEVELS = [(60.0, "A 档 60s"), (90.0, "B 档 90s"), (150.0, "C 档 150s"), (180.0, "D 档 180s")]


def _n(s, k):
    return (s.get(k, "") or "").strip()


def analyze(text, episode_total=None):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}
    issues, plan = [], []
    total = sum(s.get("dur_v") or 0 for s in shots)
    if total > RED_LINE:
        issues.append("单集 %.1fs 超过平台红线 %.0fs（超过将无法上传）" % (total, RED_LINE))
        plan.append("切集：按节拍断点切为 ≤%.0fs 的集，保留卡点" % RED_LINE)
    if episode_total and abs(total - episode_total) / episode_total > 0.05:
        plan.append("与目标单集 %.0fs 偏差 %.1f%%，建议按档位折算镜长"
                    % (episode_total, abs(total - episode_total) / episode_total * 100))
    if abs(total - SUGGEST) / SUGGEST > 0.5 and total <= RED_LINE:
        plan.append("单集偏离建议值 %.0fs 较多，确认是否为刻意档位" % SUGGEST)

    seq = [_n(s, "beat")[:2].upper() for s in shots]
    cl = [i for i, b in enumerate(seq) if b == "CL"]
    if not cl:
        issues.append("缺集末卡点镜（CL 节拍）")
        plan.append("在集末补 1 个 CL 镜（信息断点，0.8–1.5s，硬切收尾）")
    else:
        last_cl = cl[-1]
        if last_cl < len(shots) - 3:
            plan.append("卡点镜位置偏早（第 %d 镜 / 共 %d 镜），建议移到集末" % (last_cl + 1, len(shots)))
        tail = shots[last_cl]
        if _n(tail, "trans") and not any(k in _n(tail, "trans") for k in ("硬切", "闪黑")):
            issues.append("卡点镜转场为 %s，应硬切或闪黑收尾" % _n(tail, "trans"))
        if (tail.get("dur_v") or 0) > 2.0:
            issues.append("卡点镜 %.1fs 过长，应 0.8–1.5s" % (tail.get("dur_v") or 0))
        has_break = ("？" in _n(tail, "line") or "？" in _n(tail, "line")
                     or _n(tail, "size").upper() in ("CU", "ECU", "INS")
                     or re.search(r"定格|黑切|未露脸|屏幕亮|门被", _n(tail, "visual")))
        if not has_break:
            issues.append("卡点镜非信息断点（无问句/特写/定格等断点信号）")
            plan.append("卡点改信息断点：半句话、未露脸的人、亮起的屏、被推开的门")

    # 切集建议（若超红线）
    if total > RED_LINE:
        acc, cut_at = 0.0, []
        for i, s in enumerate(shots):
            acc += s.get("dur_v") or 0
            if acc >= RED_LINE * 0.9 and seq[i] in ("CL", "EM", "TW"):
                cut_at.append(s["no"])
                acc = 0.0
        if cut_at:
            plan.append("建议切集点：%s（按节拍断点，保留卡点）" % "、".join(cut_at[:5]))

    return {"pass": not issues, "issues": issues, "plan": plan,
            "stats": {"total": round(total, 1), "red": RED_LINE, "suggest": SUGGEST,
                      "shots": len(shots), "cl": len(cl),
                      "level": next((lab for v, lab in LEVELS if total <= v + 1), "超红线")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--episode-total", type=float)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text, a.episode_total)
    print("集末卡点与单集时长红线规划")
    print("  单集 %.1fs（红线 %.0fs / 建议 %.0fs）｜ 档位 %s ｜ 卡点镜 %d"
          % (r["stats"]["total"], r["stats"]["red"], r["stats"]["suggest"],
             r["stats"]["level"], r["stats"]["cl"]))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for p in r["plan"]:
        print("  [PLAN ] " + p)
    print("  结论：%s" % ("PASS" if r["pass"] else "FAIL"))
    return 0 if r["pass"] else 1


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    r = analyze(gold)
    chk("金样本 PASS", r["pass"])
    chk("金样本未超红线", r["stats"]["total"] <= RED_LINE)
    chk("金样本有卡点镜", r["stats"]["cl"] >= 1)

    n1 = analyze(hslib.golden_variant([("SC01", 5, "|广角|2.4", "|广角|150.0")]))
    chk("负向：超单集红线被拦截", any("红线" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC03", 8, "硬切|路灯钠黄逆光", "叠化|路灯钠黄逆光")]))
    chk("负向：卡点非硬切被拦截", any("硬切" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC03", 8, "|CL|", "|EM|")]))
    chk("负向：缺卡点镜被拦截", any("卡点" in i for i in n3["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("clip_cut_planner self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
