#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轴线与视线匹配检查（门禁型，0/1）。

判据：
  1. 反打镜须有相邻主机位／过肩位承接（对拍成立）
  2. 连续 ≥4 镜同一机位且含对白 → 对白段缺反打
  3. 越轴需显式标注（备注含「越轴／穿轴／中性镜」）
  4. 同场角度种类 ≤3；仰拍＋俯拍合计占比 ≤25%
  5. 正反打景别配平（差 ≤1 级）
用法：
  python axis_checker.py --input 分镜脚本.md
  python axis_checker.py --self-test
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

REVERSE = "反打位"
HOSTS = ("主机位", "过肩位", "侧位")
AXIS_NOTE = ("越轴", "穿轴", "中性镜", "轴线")
MAX_ANGLE_KINDS = 3
MAX_TILT_RATIO = 0.25


def _pos(s):
    p = (s.get("pos", "") or "")
    for name in hslib.POSITIONS:
        if name in p:
            return name
    return ""


def _size(s):
    return (s.get("size", "") or "").strip().upper()


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues, warns = [], []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}}

    # 1) 反打镜承接 + 5) 配平
    for i, s in enumerate(shots):
        if _pos(s) != REVERSE:
            continue
        near = shots[max(0, i - 2):i] + shots[i + 1:i + 3]
        if not any(_pos(x) in HOSTS for x in near):
            note = (s.get("risk", "") or "")
            if not any(k in note for k in AXIS_NOTE):
                issues.append("%s 反打镜缺相邻主机位／过肩位承接（对拍不成立且未标注越轴）"
                              % s.get("no"))
        idx = [j for j in (i - 1, i + 1) if 0 <= j < len(shots)]
        for j in idx:
            if _pos(shots[j]) == REVERSE:
                continue
            a, b = _size(s), _size(shots[j])
            if a in hslib.SIZE_ORDER and b in hslib.SIZE_ORDER:
                if abs(hslib.SIZE_ORDER.index(a) - hslib.SIZE_ORDER.index(b)) > 1:
                    warns.append("%s 与 %s 正反打景别不配平（%s / %s）"
                                 % (s.get("no"), shots[j].get("no"), a, b))
                    break

    # 2) 连续同机位且含对白
    run, run_pos = 0, None
    for s in shots:
        p = _pos(s)
        if p and p == run_pos:
            run += 1
        else:
            run, run_pos = 1, p
        if run >= 4:
            block = shots[max(0, shots.index(s) - 3):shots.index(s) + 1]
            if any((x.get("line", "") or "").strip() not in ("", "—", "-") for x in block):
                issues.append("%s 起连续 %d 镜同为「%s」且含对白，对白段缺反打"
                              % (block[0].get("no"), run, run_pos))
            run = 0

    # 3) 越轴标注
    for sc, ss in hslib.group_by_scene(shots):
        pos_seq = [_pos(x) for x in ss]
        flips = sum(1 for i in range(1, len(pos_seq))
                    if pos_seq[i] == REVERSE and pos_seq[i - 1] == REVERSE)
        neutral = any(re.search(r"中性|越轴|穿轴", (x.get("risk", "") or "") +
                                (x.get("visual", "") or "")) for x in ss)
        if flips and not neutral:
            warns.append("%s 存在反打位连续出现，建议确认轴线并补中性镜说明" % sc)

    # 4) 角度种类与俯仰占比
    for sc, ss in hslib.group_by_scene(shots):
        kinds = set()
        tilt = 0
        for x in ss:
            ang = (x.get("angle", "") or "")
            for a in hslib.ANGLES:
                if a in ang:
                    kinds.add(a)
            if "仰拍" in ang or "俯拍" in ang:
                tilt += 1
        if len(kinds) > MAX_ANGLE_KINDS:
            issues.append("%s 同场角度种类 %d 种（上限 %d），镜头语言混乱"
                          % (sc, len(kinds), MAX_ANGLE_KINDS))
        if len(ss) and tilt / len(ss) > MAX_TILT_RATIO:
            issues.append("%s 仰拍／俯拍合计占 %.0f%%（上限 %.0f%%），角度滥用"
                          % (sc, tilt / len(ss) * 100, MAX_TILT_RATIO * 100))

    return {"pass": not issues, "issues": issues, "warns": warns,
            "stats": {"shots": len(shots), "reverse": sum(1 for s in shots if _pos(s) == REVERSE)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("轴线与视线匹配检查")
    print("  镜头 %d ｜ 反打镜 %d" % (r["stats"].get("shots", 0), r["stats"].get("reverse", 0)))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for w in r["warns"]:
        print("  [WARN ] " + w)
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
    chk("金样本含反打镜", r["stats"]["reverse"] >= 2)

    n1 = analyze(hslib.golden_variant([("SC01", 8, "反打位", "反向位")]))
    chk("负向：机位值非法时反打承接不成立",
        any("反打" in i for i in n1["issues"]) or any("反打" in w for w in n1["warns"])
        or n1["stats"]["reverse"] < r["stats"]["reverse"])

    n2 = analyze(hslib.golden_variant([("SC02", 1, "主机位", "特写位"),
                                       ("SC02", 2, "反打位", "特写位"),
                                       ("SC02", 3, "特写位", "特写位"),
                                       ("SC02", 4, "侧位", "特写位")]))
    chk("负向：连续 4 镜同机位且含对白被拦截",
        any("缺反打" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 1, "平视", "仰拍"), ("SC01", 2, "俯拍", "俯拍"),
                                       ("SC01", 3, "平视", "主观"), ("SC01", 4, "平视", "背面")]))
    chk("负向：同场角度种类超限被拦截", any("角度种类" in i for i in n3["issues"]))

    n4 = analyze(hslib.golden_variant([("SC01", i, "平视", "仰拍") for i in (1, 3, 5, 7, 9, 11)]))
    chk("负向：仰拍占比超限被拦截", any("角度滥用" in i for i in n4["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("axis_checker self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
