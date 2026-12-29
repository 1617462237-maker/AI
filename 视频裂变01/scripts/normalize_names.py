#!/usr/bin/env python3
"""
normalize_names.py -- 把已有的裂变成品目录统一成「空格就是空格」的命名

用户 2026-12-10 定：文件名和文件夹名里，该是空格的地方就用空格，
不用下划线或其他符号替代。本脚本对**已有产物**做一次性修正：
  - 文件名里的 `_` 还原成空格，非法字符换成空格，连续空白压缩
  - 文件夹名同理
新批次不需要跑它：video_fission.py / organize_by_drama.py 生成时已规范化。

用法:
  python normalize_names.py <目录> [--dry-run] [--exts .mp4,.srt]

安全策略:
  - 逐条打印旧名 -> 新名
  - 默认只改视频/字幕文件，**不动 fission_manifest.json 等程序数据文件**
  - 目标已存在则中止，不覆盖任何文件
  - 先改文件名，再从最深一层往上改文件夹名
  - 每条改名后核验：旧名不存在、新名存在
  - 改名结束后自动把 fission_manifest.json 里的路径同步成新名
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from naming import MANIFEST, apply_manifest, normalize_filename, normalize_name

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}


def plan_renames(root: Path, exts: set[str]) -> tuple[list[tuple[Path, Path]], list[str]]:
    """返回 (待改名清单, 冲突说明)。文件优先, 文件夹按深度倒序。"""
    files: list[tuple[Path, Path]] = []
    dirs: list[tuple[Path, Path]] = []
    conflicts: list[str] = []

    for cur, dnames, fnames in os.walk(root):
        cur_p = Path(cur)
        for fn in fnames:
            if Path(fn).suffix.lower() not in exts:
                continue
            new = normalize_filename(fn)
            if new != fn:
                files.append((cur_p / fn, cur_p / new))
        for dn in dnames:
            new_dn = normalize_name(dn)
            if new_dn != dn:
                dirs.append((cur_p / dn, cur_p / new_dn))

    # 文件夹从深到浅改名, 避免父路径先变导致子路径失效
    dirs.sort(key=lambda p: len(p[0].parts), reverse=True)

    # 冲突预检: 目标已存在
    for src, dst in files + dirs:
        if dst.exists() and dst != src:
            conflicts.append(f"{src.name} -> {dst.name} (目标已存在)")
    return files + dirs, conflicts


def main() -> int:
    ap = argparse.ArgumentParser(description="把目录内文件名/文件夹名统一成空格规范")
    ap.add_argument("root", help="要处理的目录")
    ap.add_argument("--dry-run", action="store_true", help="只预览不执行")
    ap.add_argument("--exts", default=".mp4,.srt,.ass",
                    help="参与改名的文件扩展名, 逗号分隔(默认视频与字幕, 不含json)")
    args = ap.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        print(f"[错误] 目录不存在: {root}", file=sys.stderr)
        return 2
    exts = {e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in args.exts.split(",") if e.strip()}

    targets, conflicts = plan_renames(root, exts)
    print(f"待改名 {len(targets)} 项, 冲突 {len(conflicts)} 项")
    for src, dst in targets:
        print(f"  {src.relative_to(root)}  ->  {dst.name}")
    for c in conflicts:
        print(f"  [冲突] {c}", file=sys.stderr)

    if args.dry_run:
        print("\n[dry-run] 未执行任何改名")
        return 0
    if conflicts:
        print("\n[中止] 存在冲突, 未执行任何改名。请先处理冲突项。", file=sys.stderr)
        return 1

    ok = 0
    mapping: dict[str, str] = {}
    for src, dst in targets:
        if not src.exists():
            print(f"[跳过] 源已不存在: {src}", file=sys.stderr)
            continue
        src.rename(dst)
        if src.exists() or not dst.exists():
            print(f"[失败] 核验未通过: {src.name}", file=sys.stderr)
            return 1
        mapping[src.name] = dst.name
        ok += 1
    print(f"\n完成: 改名 {ok} 项")

    if mapping:
        n = apply_manifest(root / MANIFEST, mapping)
        if n:
            print(f"清单已同步: {MANIFEST} 更新 {n} 条 output 路径")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
