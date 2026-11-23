#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨镜连续性检查（门禁型，0/1）：道具 / 服装 / 光线 / 时间。

用法：
  python continuity_checker.py --input 分镜脚本.md
  python continuity_checker.py --self-test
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

STATE_WORDS = ("脱下", "穿上", "湿", "破损", "血迹", "起球", "压痕", "散落", "握持",
               "亮起", "熄灭", "翻开", "合上", "放下", "抬起")


def _n(s, k):
    return (s.get(k, "") or "").strip()


def _section(text, key):
    m = re.search(r"##\s*[^\n]*" + key + r"[^\n]*\n(.*?)(?=\n##\s|\Z)", text, re.S)
    return m.group(1) if m else ""


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues, warns = [], []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}}

    # 1) 道具追踪表：关键镜必须存在，状态链必须非空
    prop_sec = _section(text, "道具追踪")
    rows = []
    for line in prop_sec.split("\n"):
        if not line.strip().startswith("|"):
            continue
        cells = hslib.split_row(line)
        if cells and not hslib.is_sep_row(cells) and cells[0] != "道具":
            rows.append(cells)
    if not rows:
        issues.append("缺道具追踪表（无法校验道具连续性）")
    idx = {s["no"]: s for s in shots}
    for r in rows:
        if len(r) < 5:
            issues.append("道具追踪表列数不足 5：%s" % r[0])
            continue
        if r[1] not in idx or r[2] not in idx:
            issues.append("道具「%s」的首次/关键镜不在分镜表中" % r[0])
        if not re.search(r"→", r[3]):
            issues.append("道具「%s」状态链未用箭头描述变化" % r[0])

    # 2) 服装连续性：同场相邻镜若服装描述冲突则告警
    for sc, ss in hslib.group_by_scene(shots):
        for i in range(1, len(ss)):
            a, b = _n(ss[i - 1], "wardrobe"), _n(ss[i], "wardrobe")
            if a and b and a != b and "同前" not in b and "—" not in b:
                if any(w in a for w in STATE_WORDS) != any(w in b for w in STATE_WORDS):
                    warns.append("%s 与 %s 服装状态描述不一致，请确认是否连续"
                                 % (ss[i - 1]["no"], ss[i]["no"]))

    # 3) 光线一致性：同场色温值应一致（除刻意变化并已标注）
    for sc, ss in hslib.group_by_scene(shots):
        temps = {}
        for s in ss:
            m = re.search(r"(\d{4,5})\s*K", _n(s, "light"))
            if m:
                temps.setdefault(m.group(1), []).append(s["no"])
        if len(temps) > 1:
            marked = any("色温变化" in _n(s, "risk") for s in ss)
            msg = "%s 同场出现 %d 种色温：%s" % (sc, len(temps), sorted(temps))
            (warns if marked else issues).append(msg + ("（已标注变化）" if marked else ""))

    # 4) 时间一致性：同场日夜必须唯一
    for sc, ss in hslib.group_by_scene(shots):
        flags = set()
        for s in ss:
            v = _n(s, "scene")
            flags.add("日" if "日" in v else ("夜" if "夜" in v else "?"))
        flags.discard("?")
        if len(flags) > 1:
            issues.append("%s 同场日夜标注矛盾：%s" % (sc, sorted(flags)))

    # 5) 状态变化必须有一次特写交代
    for sc, ss in hslib.group_by_scene(shots):
        for s in ss:
            blob = _n(s, "prop") + _n(s, "wardrobe")
            if any(w in blob for w in STATE_WORDS):
                near = ss[max(0, ss.index(s) - 2):ss.index(s) + 3]
                if not any(_n(x, "size").upper() in ("CU", "ECU", "INS") for x in near):
                    warns.append("%s 存在道具/服装状态变化但邻镜无特写交代" % s["no"])

    return {"pass": not issues, "issues": issues, "warns": warns,
            "stats": {"shots": len(shots), "props": len(rows)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("跨镜连续性检查")
    print("  镜头 %d ｜ 道具条目 %d" % (r["stats"].get("shots", 0), r["stats"].get("props", 0)))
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
    chk("金样本道具条目 6 条", r["stats"]["props"] == 6)

    n1 = analyze(gold.replace("| 旧银链 | SC01-SH001 | SC01-SH001 | 完好→被摩挲 | 随身 |",
                              "| 旧银链 | SC09-SH001 | SC09-SH001 | 完好 | 随身 |"))
    chk("负向：道具关键镜不存在被拦截",
        any("不在分镜表中" in i for i in n1["issues"]))

    n2 = analyze(gold.replace("## 三、道具追踪表", "## 三道具备注表"))
    chk("负向：缺道具追踪表被拦截", any("缺道具追踪表" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 6, "K窗侧暖+侧光", "K窗侧暖2700K+侧光")]))
    chk("负向：同场色温冲突被捕获",
        any("色温" in i for i in n3["issues"]) or any("色温" in w for w in n3["warns"]))

    n4 = analyze(gold.replace("| SC01 出租屋·内·夜 |", "| SC01 出租屋·内·日 |", 1))
    chk("负向：同场日夜矛盾被捕获", any("日夜标注矛盾" in i for i in n4["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("continuity_checker self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
