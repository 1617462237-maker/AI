#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""特殊场景适配检查（门禁型，0/1）：户外 / 车内 / 夜戏 / 雨戏 / 群戏 / 动作戏。

用法：
  python special_scene_checker.py --input 分镜脚本.md
  python special_scene_checker.py --self-test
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

OUTDOOR = ("外", "露天", "街", "天台", "停车场", "广场")
SMALL = ("车内", "出租屋", "卧室", "卫生间", "电梯", "厨房")
RAIN = ("雨", "淋", "湿地")
NIGHT = "夜"
CROWD = re.compile(r"(人群|众人|群演|三人以上|多人在场|围观)")
DANGER = ("摔", "打斗", "火", "烟", "玻璃", "高空", "落水", "刀", "撞车", "飙车")
SAFE = ("护具", "替身", "软垫", "安全距离", "封闭场地", "预案", "许可", "限速")


def _n(s, k):
    return (s.get(k, "") or "").strip()


def analyze(text):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}
    issues, plan, kinds = [], [], set()
    risk_rows = set()
    m = re.search(r"##\s*[^\n]*风险[^\n]*\n(.*?)(?=\n##\s|\Z)", text, re.S)
    if m:
        for line in m.group(1).split("\n"):
            if line.strip().startswith("|"):
                c = hslib.split_row(line)
                if c and not hslib.is_sep_row(c) and c[0] != "镜号":
                    risk_rows.add(c[0])

    for sc, ss in hslib.group_by_scene(shots):
        place = _n(ss[0], "scene")
        blob = " ".join(_n(s, "visual") + _n(s, "action") for s in ss)
        is_out = any(k in place for k in OUTDOOR)
        is_small = any(k in place for k in SMALL)
        is_night = NIGHT in place
        is_rain = any(k in blob + place for k in RAIN)
        is_crowd = bool(CROWD.search(blob))

        if is_out:
            kinds.add("户外")
            if not re.search(r"备用|阴天|光比调整|时段", text):
                issues.append("%s 户外戏未标注备用方案（阴天光比调整或拍摄时段）" % sc)
                plan.append("%s：在风险栏补「备用方案：阴天提高辅光比至 2:1」" % sc)
            if "许可" not in text and "人流" not in text:
                plan.append("%s：公共场地建议标注拍摄许可与人流控制" % sc)
        if is_small:
            kinds.add("小空间")
            for s in ss:
                if re.search(r"环绕|升降", _n(s, "move")) and "小空间" not in _n(s, "risk"):
                    issues.append("%s 小空间使用环绕/升降，场地不可执行" % s["no"])
        if is_night:
            kinds.add("夜戏")
            if not re.search(r"\d{4,5}\s*K", " ".join(_n(s, "light") for s in ss)):
                plan.append("%s：夜戏建议标注色温值（内 2700–3200K / 外 4000–5000K）" % sc)
            if is_out and "灯具" not in text and "电源" not in text:
                plan.append("%s：夜外戏建议标注灯具与电源方案" % sc)
        if is_rain:
            kinds.add("雨戏")
            if not re.search(r"湿度|湿|防雨", text):
                plan.append("%s：雨戏建议逐镜登记服装湿度等级（微湿/半湿/全湿）" % sc)
        if is_crowd:
            kinds.add("群戏")
            if not re.search(r"三层|纵深|前排|后排", text):
                plan.append("%s：群戏建议用「前排主体+中排虚化+后排轮廓」三层纵深" % sc)

    for s in shots:
        blob = _n(s, "visual") + _n(s, "action")
        if any(k in blob for k in DANGER):
            if s["no"] not in risk_rows and not any(w in _n(s, "risk") for w in SAFE):
                issues.append("%s 危险动作未登记风险且无安全标注" % s["no"])
                plan.append("%s：风险栏补安全方案（护具/替身/软垫/封闭场地）" % s["no"])

    return {"pass": not issues, "issues": issues, "plan": plan,
            "stats": {"shots": len(shots), "kinds": sorted(kinds),
                      "risk_rows": len(risk_rows)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("特殊场景适配检查")
    print("  镜头 %d ｜ 场景类型 %s ｜ 风险登记 %d 条"
          % (r["stats"]["shots"], r["stats"]["kinds"], r["stats"]["risk_rows"]))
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
    chk("金样本识别到夜戏", "夜戏" in r["stats"]["kinds"])
    chk("金样本识别到户外（停车场）", "户外" in r["stats"]["kinds"])

    n1 = analyze(hslib.golden_variant([("SC01", 5, "固定|广角", "环绕·大幅·缓·绕主体|广角")]))
    chk("负向：小空间环绕被拦截", any("小空间" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC01", 1, "手腕上的旧银链特写", "玻璃碎裂，碎屑飞溅")]))
    chk("负向：危险动作未登记被拦截", any("危险动作" in i for i in n2["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("special_scene_checker self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
