#!/usr/bin/env python3
"""
rename_effect_cn.py -- 把已生成成片文件名里的英文缩写手法段换回中文短名

2026-12-14 用户定版: 手法段用中文短名, 多个用 + 连接。
  锐化 / 缩放 / 加速 / 抽帧 / 掐头去尾 / 调色 / 噪点 / 音频重构 / 钩子
  例: 剧名-261214-视频裂变衍生-SYY-SZC-01.mp4
   -> 剧名-261214-视频裂变衍生-SYY-锐化+缩放+调色-01.mp4

优先用 fission_manifest.json 里的 effects 字段(英文 key)还原, 最准;
清单缺失时按字母表反查。

用法:
  python rename_effect_cn.py <目录>           # 预览
  python rename_effect_cn.py <目录> --apply   # 执行并同步 fission_manifest.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from naming import is_new_style
from video_fission import EFFECT_CN, EFFECT_TAG

MANIFEST = "fission_manifest.json"
IDX_RE = re.compile(r"^(?P<head>.+)-(?P<idx>\d{2})$")
FULL_TO_KEY = {v: k for k, v in EFFECT_CN.items()}  # 中文全名 -> 英文key
# 字母表: 旧缩写形态兜底反查
LETTER_TO_KEY = {
    "S": "sharpen",
    "Z": "zoom",
    "F": "speed",
    "D": "frame_drop",
    "T": "trim",
    "C": "color",
    "N": "noise",
    "A": "audio_remix",
    "H": "hook",
}


def build_plan(root: Path) -> list[tuple[Path, Path, str]]:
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
        if is_new_style(p.stem):
            continue          # v2.11 新格式的手法段在剧名前面, 不是这个工具的活
        m = IDX_RE.match(p.stem)
        if not m:
            continue
        head = m.group("head")
        if "-" not in head:
            continue
        base, old_tag = head.rsplit("-", 1)
        # 已经是中文形态(含非 ASCII)就跳过
        if not re.fullmatch(r"[A-Z]+", old_tag):
            continue

        # 清单里存的可能是英文 key, 也可能是中文全名(EFFECT_CN), 两种都归一成 key
        raw = effects_by_path.get(str(p)) or []
        keys = []
        for item in raw:
            if item in EFFECT_TAG:
                keys.append(item)
            elif item in FULL_TO_KEY:
                keys.append(FULL_TO_KEY[item])
        if not keys:
            keys = [LETTER_TO_KEY[c] for c in old_tag if c in LETTER_TO_KEY]
        if len(keys) != len(old_tag):
            print(f"[跳过] 手法无法对齐: {p.name}")
            continue
        cn_tag = "+".join(EFFECT_TAG[k] for k in keys)
        new = p.with_name(f"{base}-{cn_tag}-{m.group('idx')}{p.suffix}")
        if new != p:
            plan.append((p, new, cn_tag))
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
