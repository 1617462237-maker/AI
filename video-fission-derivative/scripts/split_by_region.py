#!/usr/bin/env python3
"""
split_by_region.py -- 把成片按文件名尾巴的 -国内 / -国外 分进两个子文件夹

2026-12-14 用户定：每个剧名文件夹里再建「国内」「国外」两个文件夹区分素材。
  剧名/
    国内/  ...-SYY-01-国内.mp4 ...
    国外/  ...-SYY-01-国外.mp4 ...

用法:
  python split_by_region.py <导出根目录>            # 处理根目录下每个剧名文件夹
  python split_by_region.py <单个剧名文件夹>        # 只处理这一个
  加 --dry-run 只预览不动盘
完成后会把 fission_manifest.json 的 output 路径同步到新位置。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from naming import parse_stem  # noqa: E402

MANIFEST = "fission_manifest.json"
REGIONS = ("国内", "国外")


def region_of(p: Path) -> str:
    parsed = parse_stem(p.stem)
    if not parsed:
        return ""
    return parsed.get("region") or ""


def process_dir(d: Path, apply: bool) -> int:
    """把一个剧名文件夹里的 mp4 按地区挪进 国内/ 国外/，返回挪动条数。"""
    n = 0
    for p in sorted(d.iterdir()):
        if not (p.is_file() and p.suffix.lower() == ".mp4"):
            continue
        region = region_of(p)
        if region not in REGIONS:
            continue
        dst_dir = d / region
        dst = dst_dir / p.name
        if dst.exists():
            print(f"[跳过] 目标已存在: {dst}")
            continue
        if not apply:
            print(f"  {d.name}/{p.name}  ->  {d.name}/{region}/{p.name}")
        else:
            dst_dir.mkdir(exist_ok=True)
            shutil.move(str(p), str(dst))
        n += 1
    return n


def sync_manifest(root: Path, manifests: list[Path]) -> int:
    """把清单里的 output 路径按文件名索引到真实位置（可能已挪进 国内/国外）。"""
    index: dict[str, str] = {}
    for p in root.rglob("*.mp4"):
        index.setdefault(p.name, str(p.resolve()))
    n = 0
    for mf in manifests:
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        changed = False
        for recs in data.values():
            if not isinstance(recs, list):
                continue
            for r in recs:
                if not (isinstance(r, dict) and r.get("output")):
                    continue
                name = Path(str(r["output"]).replace("\\", "/")).name
                real = index.get(name)
                if real and str(r["output"]) != real:
                    r["output"] = real
                    n += 1
                    changed = True
        if changed:
            mf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="按 -国内/-国外 把成片分进子文件夹")
    ap.add_argument("root", help="导出根目录（内含剧名文件夹），或单个剧名文件夹")
    ap.add_argument("--dry-run", action="store_true", help="只预览不动盘")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    apply = not args.dry_run

    # 根目录直接有 mp4 → 当作单个剧名文件夹；否则遍历子目录
    if any(p.is_file() and p.suffix.lower() == ".mp4" for p in root.iterdir()):
        dirs = [root]
    else:
        dirs = sorted(d for d in root.iterdir() if d.is_dir() and d.name not in REGIONS)

    total = 0
    for d in dirs:
        # 已经有 国内/国外 子文件夹的也处理一遍（幂等）
        total += process_dir(d, apply)

    manifests = [root / MANIFEST] + [d / MANIFEST for d in dirs if (d / MANIFEST).exists()]
    manifests = list(dict.fromkeys(m for m in manifests if m.exists()))
    if apply:
        n = sync_manifest(root, manifests)
        print(f"已处理 {total} 条 -> 国内/国外 子文件夹；清单更新 {n} 条")
    else:
        print(f"[预览] 共 {total} 条待移动（未动盘，不加 --dry-run 执行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
