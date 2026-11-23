#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""景别 / 机位 / 运镜 / 转场 语法合法性校验（门禁型，0/1）。

用法：
  python shot_grammar.py --input 分镜脚本.md
  python shot_grammar.py --self-test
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

# 景别跳级：相邻非插入镜在 SIZE_ORDER 上的跨度不得 > 2
MAX_JUMP = 2
MOVE_SPEC = re.compile(r"(小|中|大)幅|缓|快|匀速|([0-9.]+)\s*(?:度|米|m|°)")


def _idx(code):
    return hslib.SIZE_ORDER.index(code) if code in hslib.SIZE_ORDER else None


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues = []
    warns = []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}}

    for s in shots:
        no = s.get("no", "")
        code = (s.get("size", "") or "").strip().upper()
        if code not in hslib.SHOT_SIZES:
            issues.append("%s 景别不在九级体系：%r" % (no, s.get("size", "")))
        ang = (s.get("angle", "") or "").strip()
        if ang and not any(a in ang for a in hslib.ANGLES):
            issues.append("%s 摄法/角度不在体系：%r" % (no, ang))
        pos = (s.get("pos", "") or "").strip()
        if pos and not any(p in pos for p in hslib.POSITIONS):
            issues.append("%s 机位不在六类体系：%r" % (no, pos))
        mv = (s.get("move", "") or "").strip()
        if mv:
            head = re.split(r"[·\s]", mv)[0]
            if not any(head.startswith(m) for m in hslib.MOVES):
                issues.append("%s 运镜不在十种体系：%r" % (no, mv))
            elif not MOVE_SPEC.search(mv) and head != "固定":
                warns.append("%s 运镜缺幅度或速度：%r" % (no, mv))
        tr = (s.get("trans", "") or "").strip()
        if tr and not any(t in tr for t in hslib.TRANSITIONS):
            issues.append("%s 转场不在标准体系：%r" % (no, tr))
        bt = (s.get("beat", "") or "").strip()
        code_b = bt[:2].upper()
        if bt and code_b not in hslib.BEATS:
            issues.append("%s 节拍不在取词典：%r" % (no, bt))

    # 景别配比
    groups = {"close": 0, "mid": 0, "wide": 0, "far": 0}
    for s in shots:
        g = hslib.SIZE_GROUP.get((s.get("size", "") or "").strip().upper())
        if g:
            groups[g] += 1
    n = max(1, len(shots))
    ratios = {k: v / n for k, v in groups.items()}
    for k, (lo, hi) in hslib.CALIBER["size_ratio"].items():
        if not (lo - 1e-9 <= ratios[k] <= hi + 1e-9):
            issues.append("景别配比越界：%s 组 %.1f%%（区间 %.0f%%–%.0f%%）"
                          % (k, ratios[k] * 100, lo * 100, hi * 100))

    # 跳级（仅在同一节拍内检测；节拍切换处允许段首跳级）
    prev, prev_beat = None, None
    for s in shots:
        code = (s.get("size", "") or "").strip().upper()
        if code == "INS":
            continue
        i = _idx(code)
        if i is None:
            continue
        beat = (s.get("beat", "") or "").strip()[:2].upper()
        if prev is not None and beat == prev_beat and abs(i - prev) > MAX_JUMP:
            issues.append("%s 景别跳级 %s→%s（同节拍内跨度 > %d）"
                          % (s.get("no"), hslib.SIZE_ORDER[prev], code, MAX_JUMP))
        prev, prev_beat = i, beat

    # 空间重申镜间隔
    reappear = [i for i, s in enumerate(shots)
                if (s.get("size", "") or "").strip().upper() in ("FS", "MFS", "LS", "ELS")]
    if shots:
        last = -1
        for i in range(len(shots)):
            if i in reappear:
                last = i
            elif i - last >= 6:
                issues.append("%s 起连续 6 镜无空间重申镜（需 FS/MFS/LS）"
                              % shots[i - 5 if i >= 5 else 0].get("no"))
                last = i

    if shots[0].get("size", "").strip().upper() not in ("CU", "ECU", "INS"):
        warns.append("首镜景别非特写/插入（钩子段建议 CU/ECU/INS）")

    return {"pass": not issues, "issues": issues, "warns": warns,
            "stats": {"total": len(shots), "size_groups": groups,
                      "ratios": {k: round(v * 100, 1) for k, v in ratios.items()}}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("景别 / 机位 / 运镜 / 转场 语法校验")
    print("  镜头 %d ｜ 景别占比 %s" % (r["stats"].get("total", 0), r["stats"].get("ratios")))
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
    chk("金样本特写组占比 35-45%",
        hslib.CALIBER["size_ratio"]["close"][0] * 100 <= r["stats"]["ratios"]["close"]
        <= hslib.CALIBER["size_ratio"]["close"][1] * 100)

    # 负向用例统一在「字段代码层」构造（见 hslib.golden_variant 注释）：
    # 破坏结构化取值（景别/运镜/转场/摄法/节拍代码），与渲染格式无关，
    # 不复用正向文本做局部替换，避免因单元格空格差异而静默失效。
    n1 = analyze(hslib.golden_variant([("SC01", 1, "ECU|", "XXL|")]))
    chk("负向：非法景别被拦截", any("景别不在九级体系" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC01", 1, "|固定|中长|0.8|", "|漂移|中长|0.8|")]))
    chk("负向：非法运镜被拦截", any("运镜不在十种体系" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 1, "|硬切|K窗侧暖5600K", "|乱切|K窗侧暖5600K")]))
    chk("负向：非法转场被拦截", any("转场不在标准体系" in i for i in n3["issues"]))

    n4 = analyze(hslib.golden_variant([("SC01", 1, "平视|特写位", "斜视|特写位")]))
    chk("负向：非法摄法被拦截", any("摄法/角度不在体系" in i for i in n4["issues"]))

    n5 = analyze(hslib.golden_variant([("SC01", 5, "FS|", "MS|"), ("SC01", 6, "MFS|", "MS|"),
                                       ("SC01", 12, "LS|", "MS|")]))
    chk("负向：景别配比越界被拦截", any("景别配比越界" in i for i in n5["issues"]))

    n6 = analyze(hslib.golden_variant([("SC01", 8, "MS|", "ELS|")]))
    chk("负向：同节拍内景别跳级被拦截", any("跳级" in i for i in n6["issues"]))

    n7 = analyze(hslib.golden_variant([("SC01", 1, "HK|", "ZZ|")]))
    chk("负向：非法节拍被拦截", any("节拍不在取词典" in i for i in n7["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("shot_grammar self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
