#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
清理「重新剪辑」备注重复行：同一部剧（同一剧名）只保留**日期最新**的那条备注行，
旧日期的备注行删除；同一天有多行时保留靠后的那一行。

用户口径（2026-12-30）：只要剪辑最新日期的就可以了，旧日期的不要填写。

保护：
- 只处理「备注非空」且同剧名备注行 >= 2 的组；
- 一组里只有一行有备注的，绝不动（那行就是唯一记录）；
- 不碰备注为空的行、不碰原剧名为空的行。

用法：
  python scripts/dedupe_remarks.py            # 预览，列出要删的行
  python scripts/dedupe_remarks.py --apply    # 真删
"""
import argparse
import json
import os
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import feishu_backfill as fb

PLAN_FILE = os.path.join(fb.TMP_DIR, "dedupe_remark_plan.json")


def build_plan(rows):
    groups = {}
    for r in rows:
        k = fb.sm.canon_key(r.get("原剧名"))
        if not k:
            continue
        groups.setdefault(k, []).append(r)

    plan = []
    for k, v in groups.items():
        noted = [x for x in v if (x.get("备注") or "").strip()]
        if len(noted) < 2:
            continue
        # 日期倒序；同日期按 record_id 倒序（后写入的排在前面，保留它）
        noted.sort(key=lambda x: ((x.get("剧目新增时间") or ""), x["record_id"]), reverse=True)
        keep, dels = noted[0], noted[1:]
        plan.append({
            "drama": keep.get("原剧名"),
            "keep": {"id": keep["record_id"],
                     "date": (keep.get("剧目新增时间") or "")[:10],
                     "remark": keep.get("备注")},
            "dels": [{"id": d["record_id"],
                      "date": (d.get("剧目新增时间") or "")[:10],
                      "remark": d.get("备注")} for d in dels],
        })
    plan.sort(key=lambda x: x["drama"])
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真删（默认只预览）")
    args = ap.parse_args()

    rows = fb.load_records()
    print("表内记录数:", len(rows))
    plan = build_plan(rows)
    os.makedirs(fb.TMP_DIR, exist_ok=True)
    with open(PLAN_FILE, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)

    print("\n重复备注剧 %d 部，待删旧行 %d 条：" %
          (len(plan), sum(len(p["dels"]) for p in plan)))
    for p in plan:
        print("  %s | 保留 %s(%s) | 删 %s" % (
            p["drama"], p["keep"]["date"], p["keep"]["id"],
            ", ".join("%s(%s)" % (d["date"], d["id"]) for d in p["dels"])))

    ids = [d["id"] for p in plan for d in p["dels"]]
    if not ids:
        print("\n（无重复，未做任何操作）")
        return
    if not args.apply:
        print("\n（预览模式，未删除；加 --apply 才真删）")
        return

    res = fb.lark("base", "+record-delete", "--base-token", fb.BASE,
                  "--table-id", fb.TABLE,
                  "--json", json.dumps({"record_id_list": ids}, ensure_ascii=False),
                  "--yes")
    print("\n删除结果:", json.dumps(res, ensure_ascii=False)[:800])

    # 回读验证
    after = fb.load_records()
    left = {r["record_id"] for r in after}
    bad = [i for i in ids if i in left]
    print("回读记录数:", len(after), " 删除成功 %d/%d" % (len(ids) - len(bad), len(ids)))
    if bad:
        print("  仍在表中的:", bad)
        raise SystemExit("有记录未删除")
    # 复查：不再有同剧名多行备注
    again = build_plan(after)
    print("复查重复备注组:", len(again))
    if again:
        raise SystemExit("仍有重复备注，需人工复核")


if __name__ == "__main__":
    main()
