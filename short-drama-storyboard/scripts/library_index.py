#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识件索引与时效体检（门禁型，0/1）。

用法：
  python library_index.py            # 打印知识件清单
  python library_index.py --verify   # 数量与时效体检（0 通过 / 1 异常）
  python library_index.py --self-test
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFS = os.path.join(ROOT, "references")
RECORD_FILES = ("21-changelog.md",)          # 记录型文件不参与滞后判定
ANCHOR_PAT = re.compile(r"(?:时效锚点|知识截止|最近核验日期)[:：]\s*([0-9]{4}-[0-9]{2})")
DATE_PAT = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")


def scan():
    out = []
    if not os.path.isdir(REFS):
        return out
    for f in sorted(os.listdir(REFS)):
        if not f.endswith(".md"):
            continue
        p = os.path.join(REFS, f)
        txt = open(p, encoding="utf-8").read()
        m = ANCHOR_PAT.search(txt)
        anchor = m.group(1) if m else None
        d = DATE_PAT.search(txt)
        out.append({"file": f, "size": os.path.getsize(p), "anchor": anchor,
                    "date": "%s-%s-%s" % d.groups() if d else None,
                    "record": f in RECORD_FILES})
    return out


def lag_months(anchor, now):
    if not anchor:
        return None
    ay, am = [int(x) for x in anchor.split("-")]
    return (now[0] - ay) * 12 + (now[1] - am)


def verify(now=None):
    import datetime
    t = datetime.date.today() if not now else None
    now = now or (t.year, t.month)
    items = scan()
    issues = []
    if len(items) != hslib.CALIBER["shotlist_files"]:
        issues.append("知识件数 %d ≠ 口径 %d" % (len(items), hslib.CALIBER["shotlist_files"]))
    for it in items:
        if it["record"]:
            continue
        if not it["anchor"]:
            issues.append("%s 缺时效锚点" % it["file"])
            continue
        lag = lag_months(it["anchor"], now)
        if lag is None or lag < 0:
            issues.append("%s 时效锚点异常：%s" % (it["file"], it["anchor"]))
        elif lag > 3:
            issues.append("%s 时效滞后 %d 个月（锚点 %s）" % (it["file"], lag, it["anchor"]))
    return items, issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    items, issues = verify()
    print("知识件索引（%d 件）" % len(items))
    for it in items:
        print("  %-46s %6d B  锚点 %-8s%s"
              % (it["file"], it["size"], it["anchor"] or "—",
                 "  [记录型]" if it["record"] else ""))
    if a.verify:
        for i in issues:
            print("  [ISSUE] " + i)
        print("  结论：%s" % ("PASS" if not issues else "FAIL"))
        return 0 if not issues else 1
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    items = scan()
    chk("知识件可扫描", len(items) > 0)
    chk("知识件数 == 口径 %d" % hslib.CALIBER["shotlist_files"],
        len(items) == hslib.CALIBER["shotlist_files"])
    chk("changelog 标为记录型",
        any(x["record"] for x in items))
    chk("lag_months 计算正确", lag_months("2026-09", (2026, 9)) == 0)
    chk("lag_months 滞后 2 月", lag_months("2026-07", (2026, 9)) == 2)
    chk("lag_months 无锚点返回 None", lag_months(None, (2026, 9)) is None)

    it2, iss2 = verify(now=(2026, 9))
    chk("当月体检无 ISSUE", not iss2)
    it3, iss3 = verify(now=(2027, 6))
    chk("未来体检报滞后", any("滞后" in i for i in iss3))
    print("library_index self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
