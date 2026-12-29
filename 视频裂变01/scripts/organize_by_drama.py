#!/usr/bin/env python3
"""
organize_by_drama.py -- 按剧名把裂变成品整理进子文件夹

从文件名提取剧名（格式: 剧名-<6位日期>-<标识>-<序号>.mp4），
在根目录建同名子文件夹，分批移动并逐批核验。
不备份（按用户要求）：源文件直接移动，移动后立即核验目标存在且大小一致。

用法:
  python organize_by_drama.py <目录> [--dry-run] [--batch-size 10]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

from naming import (MANIFEST, apply_manifest, normalize_filename, normalize_name,
                    parse_stem)

# 剧名-<6位日期>-<标识>-<序号>.mp4  例: Gorda_y_Traicionada-261209-视频裂变衍生-SYY-01.mp4
DEFAULT_PATTERN = r"^(.+?)-\d{6}-.+-(\d+)\.mp4$"
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}


def apply_moves(manifest_path: Path, root: Path) -> int:
    """按文件实际位置把清单里的 output 改到 <剧名>/<文件名>，返回更新条数。

    清单里记的是整理前的平铺绝对路径；整理会把文件挪进剧名子文件夹，
    不修就会出现“清单里 185 条全部找不到实际文件”。按文件名索引实际位置最稳。
    """
    if not manifest_path.exists():
        return 0
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"[警告] 清单无法解析, 跳过同步: {manifest_path}")
        return 0

    index: dict[str, Path] = {}
    for sub in root.iterdir():
        if sub.is_dir():
            for f in sub.iterdir():
                if f.is_file():
                    index.setdefault(f.name, f)

    n = 0
    for records in data.values():
        for r in records:
            if not isinstance(r, dict) or "output" not in r:
                continue
            name = Path(str(r["output"]).replace("\\", "/")).name
            real = index.get(name)
            if real is not None and str(real) != r["output"]:
                r["output"] = str(real)
                n += 1
    if n:
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return n


def parse_drama(name: str, pattern: str) -> str | None:
    """v2.11 新格式走 parse_stem（剧名在手法后、日期前）；旧格式仍用正则兜底。"""
    parsed = parse_stem(Path(name).stem)
    if parsed and parsed.get("style") in ("new", "fprefix"):
        return normalize_name(parsed["drama"])
    m = re.match(pattern, name, re.IGNORECASE)
    return normalize_name(m.group(1).strip()) if m else None


def organize(root: Path, pattern: str, batch_size: int, dry_run: bool) -> int:
    files = sorted(f for f in os.listdir(root)
                   if (root / f).is_file() and Path(f).suffix.lower() in VIDEO_EXTS)

    # 步骤0: 文件名规范化（下划线还原成空格，用户 2026-12-10 定）
    renames: list[tuple[str, str]] = [
        (f, normalize_filename(f)) for f in files if normalize_filename(f) != f
    ]
    clash = [f"{o} -> {n}" for o, n in renames if (root / n).exists()]
    if clash:
        print("[中止] 规范化后文件名冲突:", file=sys.stderr)
        for c in clash:
            print(f"  {c}", file=sys.stderr)
        return 1
    if renames:
        print(f"文件名规范化 {len(renames)} 个（下划线/非法字符 -> 空格）")
        for old, new in renames:
            print(f"  {old}  ->  {new}")

    files = [normalize_filename(f) for f in files]

    groups: dict[str, list[str]] = {}
    skipped: list[str] = []
    for f in files:
        drama = parse_drama(f, pattern)
        if not drama:
            skipped.append(f)
            continue
        groups.setdefault(drama, []).append(f)

    print(f"共 {len(files)} 个视频, 分 {len(groups)} 部剧:")
    for drama, fs in groups.items():
        print(f"  {drama}: {len(fs)} 条")
    if skipped:
        print(f"[跳过] {len(skipped)} 个文件名不匹配: {', '.join(skipped[:5])}"
              + (" ..." if len(skipped) > 5 else ""), file=sys.stderr)

    # 输出目录本身就是剧名文件夹时（-o 直接指向已有剧名文件夹），不要再套一层同名子文件夹
    if len(groups) == 1 and root.name in groups:
        print(f"[跳过整理] 输出目录已是剧名文件夹「{root.name}」，{len(groups[root.name])} 条原地保留")
        if not dry_run:
            apply_moves(root / MANIFEST, root)
        return 0

    if dry_run:
        print("\n[dry-run] 以下移动不会执行:")
        for drama, fs in groups.items():
            for f in fs:
                print(f"  {f} -> {drama}/")
        return 0

    # 执行改名，逐条核验
    mapping: dict[str, str] = {}
    for old, new in renames:
        (root / old).rename(root / new)
        if (root / old).exists() or not (root / new).exists():
            print(f"[失败] 改名核验未通过: {old}", file=sys.stderr)
            return 1
        mapping[old] = new

    # 建子文件夹（已存在则复用，幂等）
    for drama in groups:
        (root / drama).mkdir(parents=True, exist_ok=True)

    # 分批移动，每批 <= batch_size，移完立刻核验
    pending: list[tuple[Path, Path, int]] = []
    moved = 0

    def flush() -> None:
        nonlocal moved
        for src, dst, size in pending:
            shutil.move(str(src), str(dst))
            if src.exists() or not dst.exists() or dst.stat().st_size != size:
                print(f"[失败] {dst.name} 移动核验未通过", file=sys.stderr)
                sys.exit(1)
        moved += len(pending)
        print(f"  已移动并核验 {moved}/{len(files)}")
        pending.clear()

    for drama, fs in groups.items():
        for f in fs:
            src = root / f
            dst = root / drama / f
            pending.append((src, dst, src.stat().st_size))
            if len(pending) >= batch_size:
                flush()
    if pending:
        flush()

    # 清单里的 output 记的是整理前的平铺路径，移动后要改到 <剧名>/ 下
    n = apply_moves(root / MANIFEST, root)
    if n:
        print(f"清单已同步: {MANIFEST} 更新 {n} 条 output 路径")

    if mapping:
        n = apply_manifest(root / MANIFEST, mapping)
        if n:
            print(f"清单已同步: {MANIFEST} 更新 {n} 条 output 路径")

    # 最终核验：根目录不再有散落视频，每个子文件夹数量正确
    left = [f for f in os.listdir(root)
            if (root / f).is_file() and Path(f).suffix.lower() in VIDEO_EXTS]
    print(f"\n最终核验: 根目录剩余视频={len(left)}, 子文件夹={len(groups)}")
    bad = 0
    for drama, fs in groups.items():
        actual = [f for f in os.listdir(root / drama)
                  if (root / drama / f).is_file() and Path(f).suffix.lower() in VIDEO_EXTS]
        ok = len(actual) == len(fs)
        bad += 0 if ok else 1
        print(f"  [{'OK' if ok else '异常'}] {drama}: 期望{len(fs)} 实际{len(actual)}")
    if left or bad:
        print("[错误] 核验未通过", file=sys.stderr)
        return 1
    print(f"\n整理完成: {moved} 条 -> {root}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="按剧名把裂变视频整理进子文件夹（不备份）")
    ap.add_argument("root", help="要整理的目录")
    ap.add_argument("--pattern", default=DEFAULT_PATTERN,
                    help=f"剧名提取正则, 第1捕获组为剧名 (默认: {DEFAULT_PATTERN})")
    ap.add_argument("--batch-size", type=int, default=10, help="每批移动数量(默认10)")
    ap.add_argument("--dry-run", action="store_true", help="只预览不执行")
    args = ap.parse_args()
    return organize(Path(args.root), args.pattern, args.batch_size, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
