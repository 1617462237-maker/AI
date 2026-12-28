# -*- coding: utf-8 -*-
"""素材朝向体检 —— 建任务前必跑：竖屏模板配横屏原片，平台前端会弹
「模板与原片朝向不一致」把「开始剪辑」直接拦住（点确定只关弹窗，状态永远停
awaiting_review）。所以定位素材后先查宽高，横屏剧单独处理。

用法：
  python scripts/check_aspect.py --tasks tasks_xxx.json
  python scripts/check_aspect.py --mids 213...,213...
输出：每部剧的宽高统计 + orientation（portrait/landscape）；横屏的行会标 LANDSCAPE。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ec_api  # noqa: E402


def one_material(mid):
    d = ec_api.mcp("get_material_material_id", {"material_id": int(mid)})
    return int(d.get("width") or 0), int(d.get("height") or 0)


def aspect_of(mids, sample=3):
    """抽查前 sample 集，返回 (orientation, 明细)"""
    wh = {}
    for m in list(mids)[:sample]:
        try:
            w, h = one_material(m)
        except Exception:
            continue
        if w and h:
            wh[(w, h)] = wh.get((w, h), 0) + 1
    if not wh:
        return "unknown", {}
    (w, h), _ = max(wh.items(), key=lambda kv: kv[1])
    return ("landscape" if w > h else "portrait"), wh


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks")
    ap.add_argument("--mids")
    ap.add_argument("--sample", type=int, default=3)
    ap.add_argument("--mark-hold", action="store_true",
                    help="把横屏剧在任务表里标 hold（不建任务/不收尾，等用户决定横屏模板）")
    a = ap.parse_args()

    rows = []
    if a.tasks:
        tasks = json.load(open(a.tasks, encoding="utf-8"))
        for t in tasks:
            rows.append((a.tasks, t))
    else:
        mids = [x for x in (a.mids or "").split(",") if x.strip()]
        rows.append((None, {"title": "(命令行 mids)", "mids": [int(x) for x in mids]}))

    land = []
    for path, t in rows:
        o, wh = aspect_of(t.get("mids") or [], a.sample)
        flag = "LANDSCAPE" if o == "landscape" else ""
        if o == "landscape":
            land.append(t)
        print("%-40s %-10s %s %s" % (str(t.get("title"))[:40], o,
                                      {("%dx%d" % k): v for k, v in wh.items()}, flag))
        if path and a.mark_hold and o == "landscape":
            t["hold"] = True
            t["hold_reason"] = "原片横屏（%s），竖屏模板被平台朝向校验拦住，等横屏模板" % (
                ",".join("%dx%d" % k for k in wh))
    if path and a.mark_hold:
        tmp = path + ".tmp"
        json.dump(tasks, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        print("已标记 hold：%d 部" % len(land))
    if land:
        print("横屏剧 %d 部：%s" % (len(land), "、".join(str(t.get("title"))[:30] for t in land)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
