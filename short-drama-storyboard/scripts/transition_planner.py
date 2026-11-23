#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转场规划与剪辑对齐核算（门禁型，0/1）。

用法：
  python transition_planner.py --input 分镜脚本.md [--table]
  python transition_planner.py --self-test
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

SOFT = ("闪黑", "叠化", "匹配剪", "遮挡转场", "甩接")
FAST = ("HK", "SF", "TW")


def _n(s, k):
    return (s.get(k, "") or "").strip()


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues, warns, plan = [], [], []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}

    # 1) 每镜转场已填且合法
    for s in shots:
        if not _n(s, "trans"):
            issues.append("%s 转场栏空缺" % s["no"])
        elif not any(t in _n(s, "trans") for t in hslib.TRANSITIONS):
            issues.append("%s 转场越界：%s" % (s["no"], _n(s, "trans")))

    # 2) 跨场首镜转场依据
    for _sc, ss in list(hslib.group_by_scene(shots))[1:]:
        f = ss[0]
        if not any(k in _n(f, "trans") for k in SOFT) and "声音先导" not in _n(f, "sfx"):
            issues.append("%s 为跨场首镜但无依据转场（需闪黑/叠化/匹配剪/遮挡/甩接或声音先导）"
                          % f["no"])
            plan.append("%s：建议改「闪黑」并在音效栏补「声音先导 0.5–1.0s」" % f["no"])

    # 3) 快节奏段叠化节制
    n_dissolve = sum(1 for s in shots if "叠化" in _n(s, "trans"))
    if n_dissolve > 1:
        issues.append("叠化使用 %d 处（上限 1 处，快节奏短剧易拖）" % n_dissolve)

    # 4) 声音先导与音乐进出点
    if "声音先导" not in text:
        warns.append("全片未使用声音先导，跨场衔接会偏硬")
    if not any(("BGM" in _n(s, "sfx") and "进" in _n(s, "sfx")) for s in shots):
        warns.append("未标注音乐进点，剪辑无法对齐")
    if not re.search(r"音乐骤停|BGM\s*骤停", text):
        warns.append("未使用音乐骤停，卡点悬念强度可再提升")

    # 5) 剪辑对齐表覆盖
    m = re.search(r"##\s*[^\n]*剪辑对齐[^\n]*\n(.*?)(?=\n##\s|\Z)", text, re.S)
    covers = []
    if m:
        for line in m.group(1).split("\n"):
            if not line.strip().startswith("|"):
                continue
            cells = hslib.split_row(line)
            if cells and not hslib.is_sep_row(cells) and "段落" not in cells[0]:
                covers.append(cells[1] if len(cells) > 1 else "")
    else:
        issues.append("缺剪辑对齐表")
    covered = set()
    for c in covers:
        rng = re.search(r"(SC\d{2,3})-SH(\d{3})\s*[–\-~]\s*(?:SC\d{2,3}-)?SH(\d{3})", c)
        if rng:
            for i in range(int(rng.group(2)), int(rng.group(3)) + 1):
                covered.add("%s-SH%03d" % (rng.group(1), i))
        else:
            for no in re.findall(r"SC\d{2,3}-SH\d{3}", c):
                covered.add(no)
    miss = [s["no"] for s in shots if s["no"] not in covered]
    if m and miss and len(miss) < len(shots):
        warns.append("剪辑对齐表未覆盖 %d 镜（如 %s）" % (len(miss), miss[:3]))
    if m and not covers:
        issues.append("剪辑对齐表无数据行")

    # 6) 卡点收尾
    last = shots[-1]
    if not any(k in _n(last, "trans") for k in ("硬切", "闪黑")):
        issues.append("末镜转场为 %s，卡点应硬切或闪黑收尾" % _n(last, "trans"))

    return {"pass": not issues, "issues": issues, "warns": warns, "plan": plan,
            "stats": {"shots": len(shots), "dissolve": n_dissolve,
                      "covered": len(covered)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--table", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("转场规划与剪辑对齐核算")
    print("  镜头 %d ｜ 叠化 %d 处 ｜ 对齐表覆盖 %d 镜"
          % (r["stats"].get("shots", 0), r["stats"].get("dissolve", 0),
             r["stats"].get("covered", 0)))
    if a.table:
        for s in hslib.parse_shotlist(text):
            print("  %-14s %-14s %-6s %s" % (s["no"], _n(s, "trans"),
                                             _n(s, "dur"), _n(s, "sfx")[:28]))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for w in r["warns"]:
        print("  [WARN ] " + w)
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
    chk("金样本叠化 1 处", r["stats"]["dissolve"] == 1)
    chk("金样本对齐表覆盖全部镜", r["stats"]["covered"] == 30)

    n1 = analyze(hslib.golden_variant([("SC02", 1, "|硬切|", "|—|"),
                                       ("SC02", 1, "（声音先导0.8s）", "")]))
    chk("负向：跨场首镜缺依据转场被拦截",
        any("无依据转场" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC03", 8, "硬切", "叠化")]))
    chk("负向：叠化超限与卡点非硬切被拦截",
        any("叠化使用" in i for i in n2["issues"]) and any("卡点" in i for i in n2["issues"]))

    n3 = analyze(gold.replace("BGM进·弦乐压抑", "弦乐压抑")
                     .replace("BGM 进 0.5s", "弦乐渐入"))
    chk("负向：缺音乐进点产生告警", any("音乐进点" in w for w in n3["warns"]))

    n4 = analyze(gold.replace("## 五、剪辑对齐表", "## 五、段落统计"))
    chk("负向：缺剪辑对齐表被拦截", any("缺剪辑对齐表" in i for i in n4["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("transition_planner self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
