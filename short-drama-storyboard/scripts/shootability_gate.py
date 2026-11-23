#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可拍摄性门禁（门禁型，0/1）：五问覆盖 / 一镜一义 / 场地相容 / 连续性 / 风险登记。

结论三档：PASS（无硬冲突）/ WARN（可拍但需注意）/ FAIL（存在硬冲突，必须修复）。
用法：
  python shootability_gate.py --input 分镜脚本.md
  python shootability_gate.py --self-test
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

SMALL_SPACE = ("出租屋", "卧室", "卫生间", "电梯", "车内", "厨房", "洗手间")
BIG_MOVE = ("环绕", "升降")
DANGER = ("摔", "打斗", "火", "烟", "玻璃", "高空", "落水", "刀", "撞车", "飙车")
MULTI_INFO = re.compile(r"并且|同时|然后|之后又|一边.*一边")


def _n(s, k):
    return (s.get(k, "") or "").strip()


def analyze(text):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "verdict": "FAIL", "issues": ["未解析到分镜数据行"],
                "warns": [], "stats": {}, "plan": []}
    issues, warns, plan = [], [], []

    # 1) 五问覆盖：器材(焦段) / 机位 / 时长 / 道具 / 连续性(光线或服装)
    for s in shots:
        missing = []
        if not _n(s, "lens"):
            missing.append("器材(焦段)")
        if not _n(s, "pos"):
            missing.append("机位")
        if s.get("dur_v") is None:
            missing.append("时长")
        if not _n(s, "prop"):
            missing.append("道具")
        if not (_n(s, "light") or _n(s, "wardrobe")):
            missing.append("连续性")
        if missing:
            issues.append("%s 五问缺项：%s" % (s["no"], "、".join(missing)))

    # 2) 一镜一义
    for s in shots:
        if MULTI_INFO.search(_n(s, "visual")):
            issues.append("%s 画面含多个信息点（一镜一义被破坏）" % s["no"])
            plan.append("%s：拆为「主镜 + 反应镜」，保留信息密度高的那一半先出" % s["no"])

    # 3) 场地相容性
    for sc, ss in hslib.group_by_scene(shots):
        place = _n(ss[0], "scene")
        small = any(k in place for k in SMALL_SPACE)
        for s in ss:
            mv = _n(s, "move")
            if small and any(k in mv for k in BIG_MOVE) and "小空间" not in _n(s, "risk"):
                issues.append("%s 小空间使用「%s」，场地不可执行" % (s["no"], mv))
                plan.append("%s：改「中近景 + 轻微手持弧线」替代环绕，或改「中全景 + 摇上扬」"
                            % s["no"])
        # 户外日/夜外需备用方案
        if ("外" in place) and ("日" in place) and not re.search(r"备用|阴天|光比调整", text):
            warns.append("%s 户外日戏未标注备用方案（阴天光比调整）" % sc)

    # 4) 连续性冲突
    for sc, ss in hslib.group_by_scene(shots):
        temps = set()
        for s in ss:
            m = re.search(r"(\d{4,5})\s*K", _n(s, "light"))
            if m:
                temps.add(m.group(1))
        if len(temps) > 1:
            issues.append("%s 同场色温不统一：%s" % (sc, sorted(temps)))
        days = {("日" if "日" in _n(s, "scene") else "夜") for s in ss}
        if len(days) > 1:
            issues.append("%s 同场日夜矛盾" % sc)

    # 5) 风险登记完整度
    risk_sec = re.search(r"##\s*[^\n]*风险[^\n]*\n(.*?)(?=\n##\s|\Z)", text, re.S)
    rows = []
    if risk_sec:
        for line in risk_sec.group(1).split("\n"):
            if not line.strip().startswith("|"):
                continue
            cells = hslib.split_row(line)
            if cells and not hslib.is_sep_row(cells) and cells[0] != "镜号":
                rows.append(cells)
    if not rows:
        issues.append("缺风险登记表")
    danger_shots = [s["no"] for s in shots
                    if any(k in _n(s, "action") + _n(s, "visual") for k in DANGER)]
    covered = {r[0] for r in rows}
    for no in danger_shots:
        if no not in covered:
            issues.append("%s 含危险动作但未登记风险" % no)
            plan.append("%s：在风险栏补「安全方案（护具/替身/软垫）」并登记风险表" % no)
    for r in rows:
        if len(r) < 5 or not _n({"x": r[4]}, "x"):
            warns.append("风险登记第 %s 行缺预案" % r[0])

    verdict = "FAIL" if issues else ("WARN" if warns else "PASS")
    return {"pass": verdict != "FAIL", "verdict": verdict, "issues": issues,
            "warns": warns, "plan": plan,
            "stats": {"shots": len(shots), "risk_rows": len(rows),
                      "danger": len(danger_shots)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("可拍摄性门禁")
    print("  镜头 %d ｜ 风险登记 %d 条 ｜ 危险动作镜 %d"
          % (r["stats"].get("shots", 0), r["stats"].get("risk_rows", 0),
             r["stats"].get("danger", 0)))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for w in r["warns"]:
        print("  [WARN ] " + w)
    for p in r["plan"]:
        print("  [PLAN ] " + p)
    print("  结论：%s" % r["verdict"])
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
    chk("金样本 PASS", r["verdict"] == "PASS")
    chk("金样本风险登记 7 条", r["stats"]["risk_rows"] == 7)

    n1 = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "||0.8|")]))
    chk("负向：五问缺项被拦截", any("五问缺项" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC01", 5, "林薇立于客厅中央，门框在画面左侧，空间空旷",
                                        "林薇进门并且同时看向沙发")]))
    chk("负向：一镜多信息被拦截", any("一镜一义" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 5, "固定|广角", "环绕·大幅·缓·绕主体|广角")]))
    chk("负向：小空间环绕被拦截", any("小空间" in i for i in n3["issues"]))

    n4 = analyze(hslib.golden_variant([("SC01", 1, "手腕上的旧银链特写", "玻璃碎裂，碎屑飞溅")]))
    chk("负向：危险动作未登记被拦截", any("未登记风险" in i for i in n4["issues"]))

    n5 = analyze(hslib.golden_variant([("SC01", 6, "K窗侧暖+侧光", "K窗侧暖3200K+侧光")]))
    chk("负向：同场色温不统一被拦截", any("色温不统一" in i for i in n5["issues"]))

    chk("空文本 FAIL", analyze("x")["verdict"] == "FAIL")
    print("shootability_gate self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
