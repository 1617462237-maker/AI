#!/usr/bin/env python3
"""
tag_existing_names.py -- 给旧批次补上"手法标记"

2026-12-11 之前生成的成片文件名只有 `剧名-日期-标识-编号.mp4`，看不出用了
哪些手法。本脚本读 fission_manifest.json 里记录的 effects，把文件名改成
`剧名-日期-标识-锐化+缩放-编号.mp4`，并同步清单里的 output 路径。

默认只预览（dry-run），加 --apply 才真的改名。文件在子文件夹里（按剧名整理过）
也能找到：清单路径失效时按文件名在导出目录下递归找。

用法:
  python tag_existing_names.py "C:/.../12.11/裂变导出"              # 预览
  python tag_existing_names.py "C:/.../12.11/裂变导出" --apply      # 执行
  python tag_existing_names.py <目录> --manifest <其它清单.json>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from video_fission import EFFECT_CN, EFFECT_TAG
from naming import is_new_style

MANIFEST = "fission_manifest.json"
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}
KNOWN_TAGS = set(EFFECT_TAG.values())
CN2TAG = {v: EFFECT_TAG[k] for k, v in EFFECT_CN.items()}


def find_manifest(root: Path, explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            raise SystemExit(f"[错误] 清单不存在: {p}")
        return p
    direct = root / MANIFEST
    if direct.exists():
        return direct
    hits = sorted(root.rglob(MANIFEST))
    if not hits:
        raise SystemExit(f"[错误] {root} 下找不到 {MANIFEST}")
    if len(hits) > 1:
        print(f"[提示] 找到 {len(hits)} 个清单, 用第一个: {hits[0]}", file=sys.stderr)
    return hits[0]


def build_index(root: Path) -> dict[str, Path]:
    """按文件名建索引: 清单里的路径失效时靠它找到实际文件（整理过目录也能找到）。"""
    index: dict[str, Path] = {}
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            index.setdefault(p.name, p)
    return index


def tag_of(effects: list[str], sep: str) -> str:
    tags = [CN2TAG.get(e) for e in effects or []]
    tags = [t for t in tags if t]
    # 同一个手法不该重复, 但旧清单偶尔有; 去重保序
    seen: list[str] = []
    for t in tags:
        if t not in seen:
            seen.append(t)
    return sep.join(seen)


def has_tag_segment(stem: str, sep: str) -> bool:
    """名字末尾（编号前）是否已经是纯手法段，避免重复加。"""
    m = re.match(r"^(.*)-(\d{2,3})$", stem)
    if not m:
        return False
    last = m.group(1).rsplit("-", 1)[-1]
    parts = [p for p in last.split(sep) if p.strip()]
    return bool(parts) and all(p in KNOWN_TAGS for p in parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="按清单给旧成片补上手法标记（默认只预览）")
    ap.add_argument("export_dir", help="导出目录（含 fission_manifest.json）")
    ap.add_argument("--manifest", default=None, help="清单路径（默认在导出目录里找）")
    ap.add_argument("--apply", action="store_true", help="真的改名（不加只预览）")
    ap.add_argument("--effect-sep", default="+", help="手法连接符（默认 +）")
    ap.add_argument("--all", action="store_true", help="连已带手法段的一起重排（慎用）")
    args = ap.parse_args()

    root = Path(args.export_dir)
    if not root.is_dir():
        raise SystemExit(f"[错误] 目录不存在: {root}")
    man = find_manifest(root, args.manifest)
    try:
        data: dict[str, Any] = json.loads(man.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"[错误] 清单无法解析: {man} ({exc})")

    records = [(src, r) for src, recs in data.items() if isinstance(recs, list)
               for r in recs if isinstance(r, dict) and "output" in r]
    print(f"清单: {man}\n记录: {len(records)} 条")

    index = build_index(root)

    plan: list[tuple[Path, Path, dict[str, Any]]] = []
    missing, already, no_effects, clash = [], 0, 0, []
    for _src, r in records:
        p = Path(str(r["output"]).replace("\\", "/"))
        if not p.is_file():
            p = index.get(p.name) or p
        if not p.is_file():
            missing.append(Path(str(r["output"])).name)
            continue
        tag = tag_of(r.get("effects") or [], args.effect_sep)
        if not tag:
            no_effects += 1
            continue
        stem = p.stem
        if is_new_style(stem):
            already += 1      # v2.11 新格式自带手法段, 不动
            continue
        if not args.all and has_tag_segment(stem, args.effect_sep):
            already += 1
            continue
        m = re.match(r"^(?P<base>.+)-(?P<idx>\d{2,3})$", stem)
        if not m:
            print(f"[跳过] 名字不合模板: {p.name}", file=sys.stderr)
            continue
        new = p.with_name(f"{m.group('base')}-{tag}-{m.group('idx')}{p.suffix}")
        if new == p:
            already += 1
            continue
        if new.exists() and new != p:
            clash.append((p.name, new.name))
            continue
        plan.append((p, new, r))

    for old, new, _r in plan:
        print(f"  {old.name}\n    -> {new.name}")

    print(f"\n要改名: {len(plan)} | 已带手法: {already} | 无手法记录: {no_effects} "
          f"| 文件缺失: {len(missing)} | 撞名: {len(clash)}")
    for name in missing[:10]:
        print(f"  [缺失] {name}", file=sys.stderr)
    for o, n in clash[:10]:
        print(f"  [撞名] {o} -> {n}", file=sys.stderr)

    if not args.apply:
        print("\n[dry-run] 未改动任何文件。确认无误后加 --apply 执行。")
        return 0
    if not plan:
        print("\n没有需要改名的文件。")
        return 0

    done = 0
    for old, new, r in plan:
        try:
            old.rename(new)
        except OSError as exc:
            print(f"[失败] {old.name}: {exc}", file=sys.stderr)
            continue
        r["output"] = str(new)
        done += 1
    man.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n完成: 改名 {done} 条, 清单已同步: {man}")
    return 0 if done == len(plan) else 1


if __name__ == "__main__":
    raise SystemExit(main())
