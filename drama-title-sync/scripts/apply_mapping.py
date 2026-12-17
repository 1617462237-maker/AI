#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 mapping.json 改剧名：文件夹名 + 视频文件名里的剧名段，其它段原样保留。

用法:
  python apply_mapping.py --root "<裂变导出目录>" --mapping mapping.json            # 预览
  python apply_mapping.py --root "<裂变导出目录>" --mapping mapping.json --apply    # 执行

规则:
  - 文件名必须含 date_tag（如 -261217-SYY）；date_tag 左边 = 前缀 + 手法 + 剧名。
  - 只替换剧名段（旧文件夹名 -> 新名字），序号/地区/日期/手法一律不动。
  - 先改文件后改文件夹；已改过的自动跳过，重复跑是空操作。
  - 目标已存在直接中止，绝不覆盖。
"""
import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--mapping", required=True)
    ap.add_argument("--apply", action="store_true", help="不加只预览")
    args = ap.parse_args()

    root = Path(args.root)
    data = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    tag = data["date_tag"]
    items = data["items"]

    news = [it["new"] for it in items]
    if len(set(news)) != len(news):
        sys.exit("mapping 里有重复的新名字，先修正再跑")

    plan = []  # (dir, old, new, [file renames])
    errors = []
    for it in items:
        old, new = it["old"], it["new"]
        d_old, d_new = root / old, root / new
        if d_new.is_dir() and not d_old.is_dir():
            d = d_new  # 已经改过
        elif d_old.is_dir():
            d = d_old
        else:
            errors.append(f"文件夹不存在: {old}")
            continue

        file_ops = []
        for f in sorted(d.rglob("*.mp4")):
            stem = f.stem
            i = stem.find(tag)
            if i <= 0:
                errors.append(f"文件名缺日期段，跳过: {f}")
                continue
            left, right = stem[:i], stem[i:]
            if left.endswith(new):
                continue
            if not left.endswith(old):
                errors.append(f"剧名段与文件夹名不一致，跳过: {f.name}")
                continue
            pre = left[: -len(old)]
            nf = f.with_name(pre + new + right + f.suffix)
            if nf.exists():
                errors.append(f"目标已存在: {nf.name}")
                continue
            file_ops.append((f, nf))
        plan.append((d, old, new, file_ops))

    total_files = sum(len(p[3]) for p in plan)
    rename_dirs = sum(1 for d, old, new, _ in plan if d.name != new)
    print(f"{'执行' if args.apply else '预览'}: 文件夹 {len(plan)} 个，待改文件夹名 {rename_dirs} 个，待改文件 {total_files} 个")
    for d, old, new, ops in plan:
        if not ops and d.name == new:
            continue
        print(f"  [{d.name}] -> [{new}]  文件 {len(ops)}")
    if errors:
        print("\n问题:")
        for e in errors:
            print("  !!", e)

    if not args.apply:
        print("\n预览模式，未动磁盘。确认后加 --apply。")
        return

    if errors:
        sys.exit("存在上面列出的问题，中止。修好再跑。")

    done_f = 0
    for d, old, new, ops in plan:
        for src, dst in ops:
            src.rename(dst)
            done_f += 1
    done_d = 0
    for d, old, new, _ in plan:
        if d.name == new:
            continue
        tgt = d.parent / new
        if tgt.exists():
            sys.exit(f"目录目标已存在，中止: {tgt}")
        d.rename(tgt)
        done_d += 1

    print(f"\n完成：改文件 {done_f} 个，改文件夹 {done_d} 个")

    print("校验:")
    bad = 0
    for it in items:
        d = root / it["new"]
        fs = list(d.rglob("*.mp4")) if d.is_dir() else []
        off = [f.name for f in fs if not f.stem.split(tag)[0].endswith(it["new"])]
        bad += len(off)
        print(f"  {len(fs):3d} {'ok ' if not off else 'BAD'} {it['new']}")
    if bad:
        sys.exit(f"有 {bad} 个文件未对齐，请检查")


if __name__ == "__main__":
    main()
