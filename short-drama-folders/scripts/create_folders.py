#!/usr/bin/env python3
"""Batch create short drama episode folders from Chinese+English title pairs.

Input: tab-separated pairs, one per line (Chinese\\tEnglish or English\\tChinese).
Output: folders named "EnglishTitle中文Title" (English first, its spaces kept, no gap).

Usage:
    python create_folders.py <target_dir> < pairs.txt
    echo -e "暴君女王\tThe Tyrant's Queen" | python create_folders.py ./11.10
"""

import os
import re
import sys


def is_chinese(text: str) -> bool:
    """Check if text contains Chinese characters."""
    return bool(re.search(r'[\u4e00-\u9fff]', text))


def parse_pair(line: str) -> tuple[str, str] | None:
    """Parse a tab-separated line into (chinese_title, english_title)."""
    line = line.strip()
    if not line or line.startswith('#'):
        return None

    parts = line.split('\t')
    if len(parts) < 2:
        # Fallback: if no tab, try treating the whole line
        return None

    chinese = english = None
    for part in parts:
        part = part.strip()
        if is_chinese(part):
            chinese = part
        else:
            english = part

    if not chinese or not english:
        return None

    return chinese, english


def build_folder_name(chinese: str, english: str) -> str:
    """Build folder name: English (with spaces) + Chinese (no gap)."""
    # Strip trailing "-英文" / "- 英文" / "- English" suffix
    chinese = re.sub(r'\s*-\s*(英文|English)\s*$', '', chinese).strip()
    english = re.sub(r'\s*-\s*(英文|English)\s*$', '', english).strip()

    return f"{english}{chinese}"


def main():
    if len(sys.argv) < 2:
        print("Usage: python create_folders.py <target_directory>", file=sys.stderr)
        sys.exit(1)

    target = sys.argv[1]
    if not os.path.isdir(target):
        print(f"Error: target directory does not exist: {target}", file=sys.stderr)
        sys.exit(1)

    pairs = []
    for line in sys.stdin:
        result = parse_pair(line)
        if result:
            pairs.append(result)

    if not pairs:
        print("No valid title pairs found in input.", file=sys.stderr)
        sys.exit(1)

    created = []
    for chinese, english in pairs:
        name = build_folder_name(chinese, english)
        path = os.path.join(target, name)
        os.makedirs(path, exist_ok=True)
        created.append(name)

    print(f"Created {len(created)} folders in {target}:")
    for name in created:
        print(f"  {name}")


if __name__ == '__main__':
    main()