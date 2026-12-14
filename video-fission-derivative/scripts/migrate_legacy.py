#!/usr/bin/env python3
"""
migrate_legacy.py -- 把旧命名批次批量升级成 v2.13 结构

旧：{剧名}-{日期}-{类型}-{缩写}-{手法}-{序号}.mp4（平铺在剧名文件夹里）
新：{类型}-{手法}-{剧名}-{日期}-{缩写}-{序号}-国内/国外.mp4
    剧名/国内/…-国内.mp4  +  剧名/国外/…-国外.mp4（同一份内容复制两份）

用法:
  python migrate_legacy.py <剧目录>            # 预览
  python migrate_legacy.py <剧目录> --apply    # 执行
<剧目录> 下每个子文件夹是一个剧名（也支持把单个剧名文件夹当参数）。
会同步所在目录（或其父目录）的 fission_manifest.json：每条旧记录 -> 国内+国外两条。

只动能按旧模板解析的文件；解析不了的原样跳过并列出。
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

from naming import build_stem, parse_stem  # noqa: E402

MANIFEST = "fission_manifest.json"
REGIONS = ("国内", "国外")


def upgrade_dir(d: Path, apply: bool, mapping: dict, skipped: list) -> int:
    n = 0
    for p in sorted(d.glob("*.mp4")):
        ps = parse_stem(p.stem)
        if not ps or ps.get("style") != "old" or ps.get("drama") != d.name:
            skipped.append((d.name, p.name))
            continue
        parts = ps["mid"].split("-")
        head = parts[0]
        tail = parts[1] if len(parts) > 1 else ""
        effect = "-".join(parts[2:])
        variant = f"{head}-{tail}" if tail else head
        dom = build_stem(ps["drama"], ps["date"], variant, effect, ps["idx"], "国内")
        forc = build_stem(ps["drama"], ps["date"], variant, effect, ps["idx"], "国外")
        t_dom, t_for = d / "国内" / f"{dom}.mp4", d / "国外" / f"{forc}.mp4"
        if not apply:
            print(f"  {d.name}/{p.name}\n    -> 国内/{t_dom.name}\n    -> 国外/{t_for.name}")
            n += 1
            continue
        if t_dom.exists() or t_for.exists():
            skipped.append((d.name, p.name + " (目标已存在)"))
            continue
        (d / "国内").mkdir(exist_ok=True)
        (d / "国外").mkdir(exist_ok=True)
        shutil.move(str(p), str(t_dom))
        shutil.copy2(t_dom, t_for)
        mapping[p.name] = (str(t_dom.resolve()), str(t_for.resolve()))
        n += 1
    return n


def sync_manifest(cands: list[Path], mapping: dict) -> int:
    hit = 0
    for mf in cands:
        if not mf.exists():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        changed = False
        for key, recs in list(data.items()):
            if not isinstance(recs, list):
                continue
            out = []
            for r in recs:
                if not (isinstance(r, dict) and r.get("output")):
                    out.append(r)
                    continue
                name = Path(str(r["output"]).replace("\\", "/")).name
                if name in mapping:
                    dom, forc = mapping[name]
                    r2 = dict(r)
                    r2["output"] = forc
                    r["output"] = dom
                    out.append(r)
                    out.append(r2)
                    hit += 1
                    changed = True
                else:
                    out.append(r)
            data[key] = out
        if changed:
            bak = mf.with_suffix(".json.bak_pre213")
            if not bak.exists():
                shutil.copy2(mf, bak)
            mf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return hit


def main() -> int:
    ap = argparse.ArgumentParser(description="旧命名批次升级到 v2.13（新段序 + 国内/国外 子文件夹）")
    ap.add_argument("root", help="剧目录（内含剧名子文件夹）或单个剧名文件夹")
    ap.add_argument("--apply", action="store_true", help="真的动盘（否则只预览）")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    apply = args.apply
    if any(p.is_file() and p.suffix.lower() == ".mp4" for p in root.iterdir()):
        dirs = [root]
    else:
        dirs = sorted(d for d in root.iterdir() if d.is_dir() and d.name not in REGIONS)

    mapping: dict[str, tuple[str, str]] = {}
    skipped: list[tuple[str, str]] = []
    total = 0
    for d in dirs:
        total += upgrade_dir(d, apply, mapping, skipped)

    print(f"{'完成' if apply else '预览'}: {total} 条旧文件 -> 国内/国外 两份"
          + (f"，跳过 {len(skipped)} 条" if skipped else ""))
    for s in skipped[:15]:
        print("  跳过:", s)
    if apply and mapping:
        cands = [root / MANIFEST, root.parent / MANIFEST]
        n = sync_manifest(cands, mapping)
        print(f"清单同步: {n} 条旧记录 -> {n * 2} 条（国内+国外）")
    if not apply:
        print("预览模式，加 --apply 执行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
