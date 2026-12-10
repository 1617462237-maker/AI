#!/usr/bin/env python3
"""
naming.py -- 视频裂变衍生的命名规范（唯一来源，供其他脚本 import）

用户 2026-12-10 定：文件名和文件夹名里，该是空格的地方就用空格，
不用下划线或其他符号替代。

规则（normalize_name）:
  1. 下划线一律还原成空格
  2. Windows 非法字符 \\ / : * ? " < > | 换成空格（不引入其他替代符号）
  3. 连续空白压成一个空格，去首尾空白
  4. 去掉结尾的点和空格（Windows 会静默截断）

apply_manifest: 改名后把 fission_manifest.json 里的 output 路径同步成新名，
避免清单与实际文件对不上。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

MANIFEST = "fission_manifest.json"

_ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')
_SPACES = re.compile(r"\s+")


def normalize_name(text: str, fallback: str = "未命名") -> str:
    """统一命名规范：该是空格的地方就用空格，不用符号替代。"""
    s = text.replace("_", " ")
    s = _ILLEGAL_CHARS.sub(" ", s)
    s = _SPACES.sub(" ", s).strip()
    s = s.rstrip(". ")
    return s or fallback


def normalize_filename(filename: str) -> str:
    """规范化整个文件名，保留扩展名。"""
    p = Path(filename)
    return normalize_name(p.stem) + p.suffix


def apply_manifest(manifest_path: Path, mapping: dict[str, str]) -> int:
    """把改名映射套用到清单里的 output 字段, 返回更新条数。

    mapping: {旧名: 新名}，文件名和文件夹名都适用；按路径分段替换，
    分隔符原样保留（清单里可能是反斜杠或正斜杠）。
    """
    if not manifest_path.exists() or not mapping:
        return 0
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"[警告] 清单无法解析, 跳过同步: {manifest_path}")
        return 0

    def fix(p: str) -> str:
        parts = re.split(r"([\\/])", str(p))
        return "".join(x if x in ("\\", "/") else mapping.get(x, x) for x in parts)

    n = 0
    for records in data.values():
        for r in records:
            if isinstance(r, dict) and "output" in r:
                new = fix(r["output"])
                if new != r["output"]:
                    r["output"] = new
                    n += 1
    if n:
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return n
