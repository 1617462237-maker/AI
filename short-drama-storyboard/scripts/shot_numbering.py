#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""镜号编排与场次映射核查（门禁型，0/1）。

用法：
  python shot_numbering.py --input 分镜脚本.md
  python shot_numbering.py --self-test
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

NO_RE = re.compile(r"^SC(\d{2,3})-SH(\d{3})(?:-[A-Z]\d{1,2}|[A-Z])?$")


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues = []
    if not shots:
        return {"pass": False, "issues": ["未解析到任何分镜数据行"], "stats": {}}

    seen, dup = set(), []
    for s in shots:
        no = s.get("no", "")
        if no in seen:
            dup.append(no)
        seen.add(no)
    if dup:
        issues.append("重号 %d 个：%s" % (len(dup), "、".join(sorted(set(dup))[:6])))

    bad_fmt = [s["no"] for s in shots if not NO_RE.match(s.get("no", ""))]
    if bad_fmt:
        issues.append("镜号格式不合三段式 SC{场}-SH{镜}：%s" % "、".join(bad_fmt[:5]))

    scenes = hslib.group_by_scene(shots)
    for sc, ss in scenes:
        nums = []
        for s in ss:
            m = re.search(r"SH(\d{3})", s.get("no", ""))
            if m:
                nums.append(int(m.group(1)))
        if not nums:
            continue
        gaps = [n for n in range(min(nums), max(nums) + 1) if n not in nums]
        if gaps:
            issues.append("%s 镜号跳号：缺 %s" % (sc, "、".join("SH%03d" % g for g in gaps[:8])))
        if sorted(nums) != nums:
            issues.append("%s 镜号非升序排列" % sc)

    multi = {}
    for s in shots:
        sc = s.get("no", "")[:4]
        scn = (s.get("scene", "") or "").strip()
        multi.setdefault(sc, set()).add(scn.split(" ")[0] if scn else "")
    cross = [k for k, v in multi.items() if len([x for x in v if x]) > 1]
    if cross:
        issues.append("场次归属不唯一：%s" % "、".join(cross))

    empty_scene = [s["no"] for s in shots if not (s.get("scene", "") or "").strip()]
    if empty_scene:
        issues.append("场次栏为空：%s" % "、".join(empty_scene[:5]))

    declared = {}
    for line in hslib.iter_lines(text):
        if not line.startswith("|"):
            continue
        cells = hslib.split_row(line)
        if len(cells) >= 5 and re.fullmatch(r"SC\d{2,3}", cells[0]):
            m = re.search(r"(\d+)", cells[3])
            if m:
                declared[cells[0]] = int(m.group(1))
    stat = {}
    for sc, ss in scenes:
        stat[sc] = {"shots": len(ss), "declared": declared.get(sc)}
    mism = ["%s 实际 %d / 声明 %s" % (k, v["shots"], v["declared"])
            for k, v in stat.items() if v["declared"] not in (None, v["shots"])]
    if mism:
        issues.append("映射表镜数与实际不符：" + "；".join(mism))
    if not declared:
        issues.append("缺场次-镜头映射表（无法核对场次覆盖）")

    total = len(shots)
    covered = sum(v["shots"] for v in stat.values())
    return {"pass": not issues, "issues": issues,
            "stats": {"total": total, "scenes": len(scenes), "covered": covered,
                      "declared_scenes": len(declared)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("镜号编排与场次映射核查")
    print("  镜头总数 %d ｜ 场次数 %d ｜ 映射表声明的场次数 %d"
          % (r["stats"].get("total", 0), r["stats"].get("scenes", 0),
             r["stats"].get("declared_scenes", 0)))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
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
    chk("金样本 30 镜 3 场", r["stats"]["total"] == 30 and r["stats"]["scenes"] == 3)
    chk("金样本映射表覆盖全部场次", r["stats"]["declared_scenes"] == 3)

    lines = gold.split("\n")
    neg = "\n".join(l for l in lines if "SC01-SH007" not in l)
    r2 = analyze(neg)
    chk("负向：删镜触发跳号", (not r2["pass"]) and any("跳号" in i for i in r2["issues"]))

    neg3 = gold.replace("| SC01-SH008 |", "| SC01-SH008 |").replace("SC01-SH008", "SC01-SH003", 1)
    r3 = analyze(neg3)
    chk("负向：改镜号触发重号或乱序",
        (not r3["pass"]) and any(("重号" in i or "升序" in i or "跳号" in i) for i in r3["issues"]))

    neg4 = gold.replace("| 30 |", "| 28 |")
    neg4 = re.sub(r"\| 12 \| 24\.0s", "| 9 | 24.0s", neg4, count=1)
    r4 = analyze(neg4)
    chk("负向：映射表镜数与实际不符被捕获",
        any("映射表镜数" in i for i in r4["issues"]))

    chk("空文本返回 FAIL", not analyze("无内容")["pass"])
    print("shot_numbering self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
