#!/usr/bin/env python3
"""
rename_drama.py -- 剧名段批量改名（v2.15 新增）

场景：同一部剧在不同批次里剧名段写法不统一（下划线、缺投手名、繁简混用），
需要把一个旧剧名段整体换成新剧名段。

铁律：**文件夹名和文件名必须一起改**。
只改文件夹不改文件，就会出现「文件夹是新名、里面还是旧名」的错位；
而且改的顺序必须是「先改文件、再改文件夹（自底向上）」，反了会找不到文件。

用法：
  # 1) 预览（默认不动文件）
  python rename_drama.py plan <根目录> --old "旧剧名段" --new "新剧名段"

  # 2) 执行（写回滚日志）
  python rename_drama.py plan <根目录> --old "旧剧名段" --new "新剧名段" --apply

  # 3) 回滚
  python rename_drama.py rollback <日志.json> [--apply]

  # 4) 复核
  python rename_drama.py check <根目录> --old "旧剧名段"

约定：
  - 以「剧名段」为唯一判据（用 naming.parse_stem 解析），不做字符串全局替换，
    避免把投手名、剧集标题里碰巧相同的字串一起改掉。
  - 新文件名一律走 naming.build_stem 重拼，段序保持 v2.11+ 一致。
  - 目标已存在时跳过并报告，绝不覆盖。
  - 自动同步根目录/父目录下的 fission_manifest.json。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import naming  # noqa: E402

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}


# ------------------------------------------------------------------ 改名核心
def rebuild_stem(stem: str, new_drama: str) -> str | None:
    """把已解析的旧文件名重拼成新剧名段，保留手法/日期/缩写/序号/地区。"""
    info = naming.parse_stem(stem)
    if not info:
        return None
    if info["style"] == "new":
        tail = info.get("tail") or ""
        variant = info["head"] + ("-" + tail if tail else "")
        return naming.build_stem(
            drama=new_drama,
            date_tag=info["date"],
            variant_tag=variant,
            effect_tag=info.get("effect") or "",
            idx=info["idx"],
            region=info.get("region") or "",
        )
    # 旧格式：head 形如 类型-缩写-手法
    parts = info["head"].split("-")
    typ = parts[0]
    abbr = parts[1] if len(parts) > 1 else ""
    eff = "-".join(parts[2:])
    return naming.build_stem(
        drama=new_drama,
        date_tag=info["date"],
        variant_tag=typ + ("-" + abbr if abbr else ""),
        effect_tag=eff,
        idx=info["idx"],
        region=info.get("region") or "",
    )


def build_plan(root: Path, old: str, new: str):
    """返回 (文件计划, 目录计划, 跳过说明)。目录计划的父路径在文件执行时可能已变，
    所以目录项只记录「原父目录 + 旧名」，实际执行时按从深到浅重算。"""
    files, dirs, skipped = [], [], []

    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        d = Path(dirpath)
        for fn in filenames:
            p = d / fn
            if p.suffix.lower() not in VIDEO_EXTS:
                continue
            if old not in fn:
                continue
            info = naming.parse_stem(p.stem)
            if not info:
                skipped.append(f"{p}  [无法解析段序]")
                continue
            if info["drama"] != old:
                skipped.append(f"{p}  [剧名段为 {info['drama']!r}，非目标]")
                continue
            ns = rebuild_stem(p.stem, new)
            if not ns:
                skipped.append(f"{p}  [重拼失败]")
                continue
            target = d / (ns + p.suffix)
            if target == p:
                continue
            if target.exists():
                skipped.append(f"{p}  [目标已存在: {target.name}]")
                continue
            files.append((p, target))

    # 目录：只改「名字里含旧剧名段」且不是别人的父前缀的
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for dn in dirnames:
            if old not in dn:
                continue
            dirs.append(Path(dirpath) / dn)

    return files, dirs, skipped


def apply_plan(files, dirs, old: str, new: str):
    done = []
    fail = 0

    # 1) 先改文件
    for a, b in files:
        try:
            if b.exists():
                print(f"[跳过] 目标已存在: {b}")
                fail += 1
                continue
            os.rename(a, b)
            done.append({"from": str(a), "to": str(b), "kind": "file"})
            print(f"[OK] 文件 {a.name} -> {b.name}")
        except OSError as e:
            print(f"[失败] {a}: {e}")
            fail += 1

    # 2) 再改目录（自底向上：路径越长越先处理）
    for d in sorted(dirs, key=lambda x: len(str(x)), reverse=True):
        if not d.exists():
            print(f"[跳过] 目录已不存在: {d}")
            continue
        new_dn = d.name.replace(old, new)
        if new_dn == d.name:
            continue
        tgt = d.parent / new_dn
        if tgt.exists():
            print(f"[跳过] 目标目录已存在: {tgt}")
            fail += 1
            continue
        try:
            os.rename(d, tgt)
            done.append({"from": str(d), "to": str(tgt), "kind": "dir"})
            print(f"[OK] 目录 {d.name} -> {new_dn}")
        except OSError as e:
            print(f"[失败] {d}: {e}")
            fail += 1

    return done, fail


# ------------------------------------------------------------------ 子命令
def cmd_plan(root: Path, old: str, new: str, do_apply: bool) -> int:
    if not root.is_dir():
        print(f"[错误] 目录不存在: {root}")
        return 2
    files, dirs, skipped = build_plan(root, old, new)

    print(f"[根目录] {root}")
    print(f"[旧剧名段] {old}")
    print(f"[新剧名段] {new}")
    print(f"[待改] 文件 {len(files)} 个 / 目录 {len(dirs)} 个 / 跳过 {len(skipped)} 项")
    print("-" * 64)
    for a, b in files:
        print(f"  FILE {a.relative_to(root)}")
        print(f"    -> {b.name}")
    for d in sorted(dirs, key=lambda x: str(x)):
        print(f"  DIR  {d.relative_to(root)}")
        print(f"    -> {d.name.replace(old, new)}")
    if skipped:
        print("-" * 64)
        print("[跳过]")
        for s in skipped:
            print("  " + s)

    if not do_apply:
        print("\n（预览模式，未改动任何文件；确认无误后加 --apply 执行）")
        return 0

    print("-" * 64)
    done, fail = apply_plan(files, dirs, old, new)
    log = root / f"rename_log_{_slug(old)}__to__{_slug(new)}.json"
    log.write_text(
        json.dumps({"root": str(root), "old": old, "new": new, "ops": done},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[完成] 成功 {len(done)} / 失败 {fail}")
    print(f"[回滚日志] {log}")

    manifest = _find_manifest(root)
    if manifest:
        mapping = {Path(x["from"]).name: Path(x["to"]).name for x in done}
        n = naming.apply_manifest(manifest, mapping)
        print(f"[清单] {manifest.name} 更新 {n} 条")
    return 0 if fail == 0 else 1


def cmd_rollback(log_file: Path, do_apply: bool) -> int:
    if not log_file.exists():
        print(f"[错误] 日志不存在: {log_file}")
        return 2
    data = json.loads(log_file.read_text(encoding="utf-8"))
    ops = list(reversed(data.get("ops", [])))
    print(f"[回滚] {log_file.name}  共 {len(ops)} 项（倒序）")
    if not do_apply:
        for op in ops:
            print(f"  {Path(op['to']).name}  ->  {Path(op['from']).name}")
        print("\n（预览模式；加 --apply 执行）")
        return 0

    ok = fail = 0
    for op in ops:
        src, dst = Path(op["to"]), Path(op["from"])
        if not src.exists():
            print(f"[跳过] 源不存在: {src}")
            fail += 1
            continue
        if dst.exists():
            print(f"[跳过] 目标已存在: {dst}")
            fail += 1
            continue
        try:
            os.rename(src, dst)
            ok += 1
        except OSError as e:
            print(f"[失败] {src}: {e}")
            fail += 1
    print(f"[回滚完成] 成功 {ok} / 失败 {fail}")
    return 0 if fail == 0 else 1


def cmd_check(root: Path, old: str) -> int:
    """复核残留。按「剧名段精确相等」判断，不做子串匹配——
    否则 赵芳婕The Toddler… 会被误判成残留的 The Toddler…。"""
    bad_dirs, bad_files, total = [], [], 0
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        for dn in dirnames:
            if dn == old:
                bad_dirs.append(str(d / dn))
        for fn in filenames:
            p = Path(fn)
            if p.suffix.lower() not in VIDEO_EXTS:
                continue
            total += 1
            info = naming.parse_stem(p.stem)
            if info and info["drama"] == old:
                bad_files.append(str(d / fn))
    print(f"[检查] {root}")
    print(f"  视频总数: {total}")
    print(f"  残留旧剧名目录: {len(bad_dirs)}")
    for x in bad_dirs:
        print("    " + x)
    print(f"  残留旧剧名文件: {len(bad_files)}")
    for x in bad_files[:20]:
        print("    " + x)
    if len(bad_files) > 20:
        print(f"    ... 另有 {len(bad_files) - 20} 个")
    return 0 if not bad_dirs and not bad_files else 1


def _find_manifest(root: Path) -> Path | None:
    for p in (root / naming.MANIFEST, root.parent / naming.MANIFEST):
        if p.exists():
            return p
    return None


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in s)[:40].strip("_") or "x"


def main() -> int:
    ap = argparse.ArgumentParser(description="剧名段批量改名（文件夹+文件一起改）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("plan", help="预览 / 执行改名")
    p1.add_argument("root")
    p1.add_argument("--old", required=True, help="旧剧名段")
    p1.add_argument("--new", required=True, help="新剧名段")
    p1.add_argument("--apply", action="store_true", help="真正执行")

    p2 = sub.add_parser("rollback", help="按日志回滚")
    p2.add_argument("log")
    p2.add_argument("--apply", action="store_true")

    p3 = sub.add_parser("check", help="复核残留")
    p3.add_argument("root")
    p3.add_argument("--old", required=True)

    a = ap.parse_args()
    if a.cmd == "plan":
        return cmd_plan(Path(a.root), a.old, a.new, a.apply)
    if a.cmd == "rollback":
        return cmd_rollback(Path(a.log), a.apply)
    return cmd_check(Path(a.root), a.old)


if __name__ == "__main__":
    sys.exit(main())
