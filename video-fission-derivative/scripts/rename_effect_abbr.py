#!/usr/bin/env python3
"""
rename_effect_abbr.py -- 把已生成成片文件名里的中文手法段换成英文缩写

2026-12-14 用户定版: 手法段统一英文单字母, 连写、不加分隔符。
  S 锐化 / Z 缩放 / F 加速 / D 抽帧 / T 掐头去尾 / C 调色 / N 噪点 / A 音频重构 / H 钩子
  例: 剧名-261214-视频裂变衍生-SYY-锐化+缩放+调色-01.mp4
   -> 剧名-261214-视频裂变衍生-SYY-SZC-01.mp4

用法:
  python rename_effect_abbr.py <目录>           # 预览
  python rename_effect_abbr.py <目录> --apply   # 执行并同步 fission_manifest.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from video_fission import EFFECT_TAG_BY_CN

MANIFEST = "fission_manifest.json"
IDX_RE = re.compile(r"^(?P<head>.+)-(?P<idx>\d{2})$")


def build_plan(root: Path) -> list[tuple[Path, Path, str]]:
    """返回 [(旧路径, 新路径, 新手法段)]。优先用清单里的 effects 判定。"""
    effects_by_path: dict[str, list[str]] = {}
    mf = root / MANIFEST
    if mf.exists():
        data = json.loads(mf.read_text(encoding="utf-8"))
        for records in data.values():
            for r in records:
                if isinstance(r, dict) and r.get("output"):
                    effects_by_path[str(Path(r["output"]))] = r.get("effects") or []

    plan: list[tuple[Path, Path, str]] = []
    for p in sorted(root.rglob("*.mp4")):
        m = IDX_RE.match(p.stem)
        if not m:
            continue
        head = m.group("head")
        if "-" not in head:
            continue
        base, old_tag = head.rsplit("-", 1)
        # 已经是缩写形态(全 ASCII 大写字母)就跳过
        if re.fullmatch(r"[A-Z]+", old_tag):
            continue
        cn = [t for t in old_tag.split("+") if t]
        effects = effects_by_path.get(str(p)) or []
        if effects and sorted(effects) != sorted(cn):
            cn = effects  # 文件名与清单对不上时以清单为准
        abbr = "".join(EFFECT_TAG_BY_CN.get(t, "") for t in cn)
        if not abbr:
            print(f"[跳过] 手法无法识别: {p.name}")
            continue
        new = p.with_name(f"{base}-{abbr}-{m.group('idx')}{p.suffix}")
        if new != p:
            plan.append((p, new, abbr))
    return plan


def apply_plan(root: Path, plan: list[tuple[Path, Path, str]]) -> int:
    mapping: dict[str, str] = {}
    done = 0
    for old, new, _ in plan:
        if new.exists():
            print(f"[冲突] 目标已存在: {new.name}")
            continue
        old.rename(new)
        mapping[old.name] = new.name
        done += 1

    mf = root / MANIFEST
    if mf.exists() and mapping:
        data = json.loads(mf.read_text(encoding="utf-8"))
        n = 0
        for records in data.values():
            for r in records:
                if not (isinstance(r, dict) and r.get("output")):
                    continue
                p = Path(r["output"])
                if p.name in mapping:
                    r["output"] = str(p.with_name(mapping[p.name]))
                    n += 1
        # 同步手法字段为缩写(顺带把清单里的 effects 保留为中文, 便于阅读)
        mf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"清单已同步: {n} 条 output 路径")
    return done


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1]).resolve()
    apply = "--apply" in sys.argv
    plan = build_plan(root)
    print(f"待改名 {len(plan)} 条")
    for old, new, _ in plan[:8]:
        print(f"  {old.name}\n   -> {new.name}")
    if len(plan) > 8:
        print(f"  ... 其余 {len(plan) - 8} 条")
    if not apply:
        print("预览模式, 加 --apply 执行")
        return 0
    n = apply_plan(root, plan)
    print(f"已改名 {n} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
