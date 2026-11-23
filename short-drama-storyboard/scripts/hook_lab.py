#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前 3 秒钩子实验室（门禁型，0/1）：投流首屏的完播率设计。

用法：
  python hook_lab.py --input 分镜脚本.md
  python hook_lab.py --self-test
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

BAN_FIRST = ("黑场", "淡入", "空镜", "字幕介绍", "缓慢推", "日出", "航拍")
HOOK_SIZES = ("CU", "ECU", "INS")
MAX_HOOK = 4.0


def _n(s, k):
    return (s.get(k, "") or "").strip()


def analyze(text):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}
    issues, plan = [], []
    head = shots[:hslib.CALIBER["hook_shots"]]
    total = sum(s.get("dur_v") or 0 for s in head)

    if total > MAX_HOOK:
        issues.append("钩子段 %.1fs > %.1fs" % (total, MAX_HOOK))
        plan.append("压缩首 4 镜至 %.1fs 内（单镜 0.6–1.2s）" % MAX_HOOK)
    first = shots[0]
    if _n(first, "size").upper() not in HOOK_SIZES:
        issues.append("首镜景别 %s，应为 CU/ECU/INS" % _n(first, "size"))
        plan.append("首镜改特写或插入镜直给冲突")
    if (first.get("dur_v") or 0) > 1.2:
        issues.append("首镜 %.1fs > 1.2s，钩子过慢" % (first.get("dur_v") or 0))
        plan.append("首镜压到 0.6–1.2s")
    if _n(first, "beat")[:2].upper() != "HK":
        issues.append("首镜节拍为 %s，应为 HK" % (_n(first, "beat") or "空"))
        plan.append("首镜节拍标 HK")
    b1 = _n(first, "visual")
    for w in BAN_FIRST:
        if w in b1:
            issues.append("首镜含禁用元素「%s」" % w)
            plan.append("首镜删除「%s」，改为冲突直给" % w)
    if not _n(first, "line"):
        plan.append("首镜无台词：可用极短冲击字幕（≤6 字）起钩，须在字幕栏标注")

    # 前 3 秒内是否有信息物或冲突物
    if not re.search(r"[？?]|冲突|碎|倒在|血|摔|推|抓住|门被|屏幕亮",
                     " ".join(_n(s, "visual") for s in head)):
        plan.append("前 3 秒未见冲突/悬念信息点，建议加入异常物件或疑问式信息")

    return {"pass": not issues, "issues": issues, "plan": plan,
            "stats": {"head": len(head), "total": round(total, 2),
                      "first": _n(first, "size"), "beat": _n(first, "beat")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("前 3 秒钩子实验室")
    print("  钩子段 %d 镜 ｜ 合计 %.1fs ｜ 首镜 %s ｜ 节拍 %s"
          % (r["stats"]["head"], r["stats"]["total"], r["stats"]["first"], r["stats"]["beat"]))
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
    chk("金样本钩子段 ≤3.5s", r["stats"]["total"] <= 3.5)
    chk("金样本首镜特写", r["stats"]["first"] in HOOK_SIZES)

    n1 = analyze(hslib.golden_variant([("SC01", 1, "ECU|平视|特写位|固定|中长|0.8",
                                        "MS|平视|主机位|推·小幅·缓·至近|广角|2.8")]))
    chk("负向：首镜非特写且过慢被拦截", not n1["pass"])

    n2 = analyze(hslib.golden_variant([("SC01", 1, "|HK|", "|ES|")]))
    chk("负向：首镜节拍非 HK 被拦截", any("HK" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 1, "手腕上的旧银链特写", "黑场淡入，日出空镜")]))
    chk("负向：首镜禁用元素被拦截", any("禁用元素" in i for i in n3["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("hook_lab self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
