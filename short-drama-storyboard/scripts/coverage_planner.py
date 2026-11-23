#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""镜头覆盖规划（门禁型，0/1）：主镜 / 反应镜 / 插入镜 / 反打镜 / 空间重申镜五类配比。

用法：
  python coverage_planner.py --input 分镜脚本.md
  python coverage_planner.py --self-test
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

TARGET = {                       # (下限, 上限)
    "main": (0.20, 0.55),        # 主镜：MS/MCU 且承担主要信息
    "reaction": (0.15, 0.40),    # 反应镜：CU
    "insert": (0.08, 0.30),      # 插入镜：INS/ECU
    "reverse": (0.05, 0.25),     # 反打镜：机位含反打位
    "spatial": (0.08, 0.25),     # 空间重申镜：FS/MFS/LS/ELS
}


def _n(s, k):
    return (s.get(k, "") or "").strip()


def classify(shots):
    cnt = {"main": 0, "reaction": 0, "insert": 0, "reverse": 0, "spatial": 0, "other": 0}
    for s in shots:
        sz = _n(s, "size").upper()
        pos = _n(s, "pos")
        if "反打位" in pos:
            cnt["reverse"] += 1
        elif sz in ("INS", "ECU"):
            cnt["insert"] += 1
        elif sz == "CU":
            cnt["reaction"] += 1
        elif sz in ("FS", "MFS", "LS", "ELS"):
            cnt["spatial"] += 1
        elif sz in ("MS", "MCU"):
            cnt["main"] += 1
        else:
            cnt["other"] += 1
    return cnt


def analyze(text):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}
    cnt = classify(shots)
    n = max(1, len(shots))
    ratios = {k: cnt[k] / n for k in TARGET}
    issues, plan = [], []
    for k, (lo, hi) in TARGET.items():
        v = ratios[k]
        if v < lo:
            issues.append("覆盖不足：%s 类占比 %.0f%% < %.0f%%（%d 镜）"
                          % (k, v * 100, lo * 100, cnt[k]))
            plan.append("补 %s 类镜：%s" % (k, {
                "main": "MS/MCU 承载主要信息",
                "reaction": "CU 反应镜 0.8–1.5s",
                "insert": "INS/ECU 物件插入镜 0.6–1.0s",
                "reverse": "MCU 反打镜，须有相邻主机位承接",
                "spatial": "FS/MFS 双人同框重申空间",
            }[k]))
        elif v > hi:
            plan.append("%s 类占比 %.0f%% 偏高（上限 %.0f%%），建议平衡"
                        % (k, v * 100, hi * 100))

    # 每节拍块 ≥2 镜
    seq = [_n(s, "beat")[:2].upper() for s in shots]
    runs, cur = [], [seq[0]]
    for b in seq[1:]:
        if b == cur[-1]:
            cur.append(b)
        else:
            runs.append(cur)
            cur = [b]
    runs.append(cur)
    short = [r[0] for r in runs if len(r) < 2 and r[0] in ("HK", "CF", "SF")]
    for b in short:
        issues.append("节拍 %s 仅 1 镜，缺配套镜" % b)
        plan.append("节拍 %s 补反应镜或插入镜" % b)

    # 说话镜识别
    talk = [s for s in shots if _n(s, "line") and _n(s, "line") not in ("—", "-", "无")]
    talk_ratio = len(talk) / n
    if talk_ratio < 0.10:
        plan.append("说话镜占比 %.0f%% 偏低，对白承载不足" % (talk_ratio * 100))
    if talk_ratio > 0.60:
        plan.append("说话镜占比 %.0f%% 偏高，画面叙事被台词替代" % (talk_ratio * 100))

    return {"pass": not issues, "issues": issues, "plan": plan,
            "stats": {"shots": len(shots), "counts": cnt,
                      "ratios": {k: round(v * 100, 1) for k, v in ratios.items()},
                      "talk": round(talk_ratio * 100, 1)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("镜头覆盖规划")
    print("  镜头 %d ｜ 覆盖占比 %s ｜ 说话镜 %.1f%%"
          % (r["stats"].get("shots", 0), r["stats"].get("ratios"),
             r["stats"].get("talk", 0)))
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
    chk("金样本五类齐全", all(r["stats"]["counts"][k] > 0 for k in TARGET))
    chk("金样本反应镜 ≥15%", r["stats"]["ratios"]["reaction"] >= 15.0)
    chk("金样本插入镜 ≥8%", r["stats"]["ratios"]["insert"] >= 8.0)

    n1 = analyze(hslib.golden_variant([("SC01", 1, "ECU|", "MS|")]))
    chk("负向：改动后仍可计算（不崩）", isinstance(n1["stats"]["ratios"], dict))
    n2 = analyze(hslib.golden_variant([("SC01", i, "CU|", "MS|") for i in (3, 11)] +
                                      [("SC02", i, "CU|", "MS|") for i in (3, 7)] +
                                      [("SC03", 3, "CU|", "MS|")]))
    chk("负向：反应镜抽干后覆盖不足被拦截",
        any("反应" in i or "覆盖不足" in i for i in n2["issues"]) or
        n2["stats"]["ratios"]["reaction"] < 15.0)
    chk("空文本 FAIL", not analyze("x")["pass"])
    print("coverage_planner self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
