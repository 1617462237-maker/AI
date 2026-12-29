# -*- coding: utf-8 -*-
"""交付核对 —— 端原生skill 专用。

核对每个剧目录：文件数、编号 1..N 连续、有没有 ` (2)` 副本、有没有下划线残留，
并和任务表里记录的入库条数对账。交付前必跑，全部合格才收工。

用法：
  python scripts/verify_batch.py --tasks tasks_x.json --root "/海外漫剧/端原生原片/网眼/261229AI/" [--date 261229]
  python scripts/verify_batch.py --tasks tasks_a.json tasks_b.json --root ... --json out.json

退出码：0 = 全合格；1 = 有问题（看输出里的 ❌ 行）。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ec_api  # noqa: E402


def check_one(t, root, date):
    dir_name = t.get("dirName") or t.get("title")
    path = root.rstrip("/") + "/" + dir_name
    names = ec_api.list_dir(path)
    tag = "-SYY-%s-" % date if date else "-SYY-"
    mine = [n for n in names if n.startswith("AI剪-") and tag in n]
    nums = sorted(ec_api.nums_in(path)[0])
    dups = [n for n in mine if re.search(r"\(\d+\)$", n)]
    under = [n for n in mine if "_" in n]
    saved = (t.get("finish") or {}).get("saved")
    probs = []
    if not mine:
        probs.append("目录里没有本批文件")
    if nums != list(range(1, len(nums) + 1)):
        probs.append("编号不连续: %s" % nums[:20])
    if dups:
        probs.append("有副本 %d 个: %s" % (len(dups), dups[:4]))
    if under:
        probs.append("名字带下划线 %d 个: %s" % (len(under), under[:3]))
    if saved is not None and saved != len(mine):
        probs.append("入库记录 %s 条 ≠ 目录 %d 个文件" % (saved, len(mine)))
    return {"title": t.get("title"), "dir": dir_name, "files": len(mine), "saved": saved,
            "nums_ok": nums == list(range(1, len(nums) + 1)), "dups": dups, "problems": probs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", nargs="+", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--date", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()

    root = ec_api.net_path(a.root)
    rows = []
    for f in a.tasks:
        try:
            tasks = json.load(open(f, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print("读不到任务表 %s：%s" % (f, e))
            continue
        for t in tasks:
            if not (t.get("finish") or {}):
                continue
            rows.append(check_one(t, root, a.date))
    bad = [r for r in rows if r["problems"]]
    for r in rows:
        flag = "❌" if r["problems"] else "✅"
        print("%s %-44s %3d 个文件  编号连续=%s%s" % (
            flag, (r["title"] or "")[:44], r["files"], r["nums_ok"],
            ("  " + "；".join(r["problems"])) if r["problems"] else ""))
    print("---- 合计 %d 部，合格 %d 部，问题 %d 部，共 %d 个文件" % (
        len(rows), len(rows) - len(bad), len(bad), sum(r["files"] for r in rows)))
    if a.json:
        json.dump(rows, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
