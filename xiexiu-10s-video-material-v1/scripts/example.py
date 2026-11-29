#!/usr/bin/env python3
"""只读校验已排好的200槽位JSON；不评分、不渲染、不作内容验收。"""
import argparse
import collections
import json
import math
import sys
from pathlib import Path


def validate(slots):
    if not isinstance(slots, list) or len(slots) != 200:
        raise ValueError("目标批次须有恰好200个槽位")
    ranks, styles = set(), collections.Counter()
    usage = collections.defaultdict(list)
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError("每个槽位须为JSON对象")
        for key in ("rank", "clip_id", "source", "start", "end", "style"):
            if key not in slot:
                raise ValueError(f"缺少字段 {key}: {slot}")
        rank = slot["rank"]
        if type(rank) is not int or not 1 <= rank <= 200 or rank in ranks:
            raise ValueError(f"名次无效/重复: {rank}")
        ranks.add(rank)
        clip_id, source, style = slot["clip_id"], slot["source"], slot["style"]
        if not isinstance(clip_id, str) or not clip_id.strip() or not isinstance(source, str) or not source.strip():
            raise ValueError(f"第{rank}名高光ID或来源为空")
        if style not in ("dynamic", "pause", "spinner") or (rank % 2 == 1) != (style == "dynamic"):
            raise ValueError(f"第{rank}名类型不符合奇数动态、偶数暂停")
        start, end = slot["start"], slot["end"]
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end)
                or start < 0 or not 0 < end - start <= 8 + 1e-6):
            raise ValueError(f"第{rank}名时间无效或高光超过8秒")
        styles[style] += 1
        usage[clip_id].append((rank, style, source, start, end))
    if ranks != set(range(1, 201)) or styles != {"dynamic": 100, "pause": 50, "spinner": 50}:
        raise ValueError(f"槽位排名或类型数量不合要求: {dict(styles)}")
    for clip_id, entries in usage.items():
        if len(entries) > 2:
            raise ValueError(f"{clip_id} 被使用超过两次")
        if len(entries) == 2:
            if ({item[1] for item in entries} not in ({"dynamic", "pause"}, {"dynamic", "spinner"})
                    or any(item[2:] != entries[0][2:] for item in entries)):
                raise ValueError(f"{clip_id} 非法复用：须同一源时段、动态+一种暂停")
    if len(usage) < 100:
        raise ValueError("不同高光不足100段，无法合法补齐200条")
    return styles, usage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slots", type=Path, help="已排好的200槽位JSON数组")
    args = parser.parse_args()
    slots = json.loads(args.slots.read_text(encoding="utf-8-sig"))
    styles, usage = validate(slots)
    print(f"结构通过：200槽位、{len(usage)}个不同高光、{200-len(usage)}次跨类型复用；"
          f"动态{styles['dynamic']}、暂停键{styles['pause']}、旋转圈{styles['spinner']}。")
    print("注意：未检查视频文件、实际成片、对白内容、字幕或视听质量。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"校验失败：{exc}", file=sys.stderr)
        sys.exit(1)
