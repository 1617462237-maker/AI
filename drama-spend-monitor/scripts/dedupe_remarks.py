#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
清掉「同剧名多行」里旧行上重复的备注与消耗账号——**行不删**。

用户口径（2026-12-30 用户明确纠正）：
「旧剧那里不用填写备注和账户消耗，把这个删除掉即可」——
删的是**单元格里的值**，不是整行。旧行的中文剧名、语言、发布时间、素材库目录、
剪辑人员这些还得留着用。上一版误删了旧行，已复原。

规则：
- 同一剧名（canon_key 归一化）有 2 行以上「备注非空」→ 日期最新那行保留原样，
  其余旧行只把「备注」和「消耗账号」清空；其它列一律不碰。
- 只有一行备注的剧、以及备注本来为空的行，绝不动。

用法：
  python scripts/dedupe_remarks.py            # 预览
  python scripts/dedupe_remarks.py --apply    # 真清空
"""
import argparse
import json
import os
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)

import feishu_backfill as fb

PLAN_FILE = os.path.join(fb.TMP_DIR, "dedupe_remark_plan.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真清空（默认只预览）")
    args = ap.parse_args()

    rows = fb.load_records()
    print("表内记录数:", len(rows))
    plan = fb.build_dedupe_plan(rows)
    os.makedirs(fb.TMP_DIR, exist_ok=True)
    with open(PLAN_FILE, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)

    total = sum(len(p["olds"]) for p in plan)
    print("\n重复备注剧 %d 部，待清空旧行 %d 条（行保留）：" % (len(plan), total))
    for p in plan:
        print("  %s | 留 %s(%s) | 清空 %s" % (
            p["drama"], p["keep"]["date"], p["keep"]["id"],
            ", ".join("%s(%s)：%s" % (o["date"], o["id"], "、".join(o["clear"]))
                      for o in p["olds"])))

    upd = {"update_records": {}}
    for p in plan:
        for o in p["olds"]:
            if o["clear"]:
                upd["update_records"][o["id"]] = {f: None for f in o["clear"]}
    if not upd["update_records"]:
        print("\n（无重复，未做任何操作）")
        return
    if not args.apply:
        print("\n（预览模式，未改动；加 --apply 才真清空）")
        return

    with open(os.path.join(fb.TMP_DIR, "clear_payload.json"), "w", encoding="utf-8") as f:
        json.dump(upd, f, ensure_ascii=False, indent=1)
    res = fb.lark("base", "+record-batch-update", "--base-token", fb.BASE,
                  "--table-id", fb.TABLE, "--json", "@./tmp/clear_payload.json")
    print("\n清空结果:", json.dumps(res, ensure_ascii=False)[:800])

    after = fb.load_records()
    idx = {r["record_id"]: r for r in after}
    need = [(rid, f) for rid, rec in upd["update_records"].items() for f in rec]
    bad = [(i, f) for i, f in need if i in idx and (idx[i].get(f) or "").strip()]
    print("回读记录数:", len(after), " 清空 %d/%d" % (len(need) - len(bad), len(need)))
    if bad:
        raise SystemExit("有值未清空: %s" % bad)
    again = fb.build_dedupe_plan(after)
    print("复查重复备注组:", len(again))
    if again:
        raise SystemExit("仍有重复备注，需人工复核")


if __name__ == "__main__":
    main()
