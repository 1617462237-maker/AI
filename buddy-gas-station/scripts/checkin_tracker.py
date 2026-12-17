#!/usr/bin/env python3
"""Buddy 加油站台账：签到连签 + 喵喵旅行 + 能量/盲盒记录。

台账文件默认位置：~/.workbuddy/buddy-gas-station/checkin_log.json
可用环境变量 BUDDY_CHECKIN_LOG 覆盖路径。

用法：
    python3 checkin_tracker.py status        # 签到+旅行+能量综合状态
    python3 checkin_tracker.py checkin       # 记录今日签到已领
    python3 checkin_tracker.py undo          # 撤销今日签到记录
    python3 checkin_tracker.py history       # 签到历史明细
    python3 checkin_tracker.py backfill YYYY-MM-DD [...]  # 补记历史签到日期
    python3 checkin_tracker.py travel-send   # 记录今日已派喵喵出门
    python3 checkin_tracker.py travel-back   # 记录今日已接喵喵并领奖
    python3 checkin_tracker.py travel-status # 单独看旅行状态与待办提醒
    python3 checkin_tracker.py energy-set N  # 录入当前能量值 N（用户从客户端读取）
    python3 checkin_tracker.py energy-add N  # 能量增加 N
    python3 checkin_tracker.py energy-status # 查看能量与盲盒进度
    python3 checkin_tracker.py energy-open   # 记录开过一次盲盒（能量-10）
"""

import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

CYCLE = 7  # 连签节点：每 7 天额外奖励
ENERGY_PER_BOX = 10  # 每 10 能量开一次盲盒

DEFAULT_LOG = Path.home() / ".workbuddy" / "buddy-gas-station" / "checkin_log.json"


def log_path() -> Path:
    return Path(os.environ.get("BUDDY_CHECKIN_LOG", str(DEFAULT_LOG))).expanduser()


def load():
    p = log_path()
    empty = {"dates": [], "travel": {}, "energy": 0}
    if not p.exists():
        return empty
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty
        data.setdefault("dates", [])
        data.setdefault("travel", {})
        data.setdefault("energy", 0)
        if not isinstance(data["travel"], dict):
            data["travel"] = {}
        if not isinstance(data["energy"], int):
            data["energy"] = 0
        return data
    except (json.JSONDecodeError, OSError):
        return empty


def save(data):
    p = log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def current_streak(dates, today):
    """从今天（若已领）或昨天往回数连续天数。"""
    s = set(dates)
    cursor = today if today in s else today - timedelta(days=1)
    streak = 0
    while cursor in s:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def travel_info(data, today):
    """返回今日旅行状态 (sent, back, sent_today, back_today, days_out)。"""
    t = data.get("travel", {})
    sent = t.get("sent")
    back = t.get("back")
    sent_today = sent == today.isoformat()
    back_today = back == today.isoformat()
    days_out = None
    if sent:
        try:
            days_out = (today - parse(sent)).days
        except ValueError:
            days_out = None
    return sent, back, sent_today, back_today, days_out


def travel_lines(data, today):
    sent, back, sent_today, back_today, days_out = travel_info(data, today)
    lines = ["── 喵喵旅行 ──"]
    if not sent:
        lines.append("今日状态：未派出。去 头像 → 成长计划 → 派猫猫旅行，点「派出去」。")
    elif sent_today and not back_today:
        lines.append("今日状态：已派出，等待回来（约 1~4 小时）。晚些记得接喵喵领奖。")
    elif back_today:
        lines.append("今日状态：已接回并领奖 ✅")
    elif days_out is not None and days_out >= 1:
        lines.append(f"提醒：喵喵 {days_out} 天前派出，若已回来请尽快接回领奖（以客户端显示为准）。")
    else:
        lines.append("今日状态：派出记录异常，请以客户端实际显示为准。")
    lines.append("提示：收益看稀有度（R 约 5~6 分，UR 8~10 分，10 分封顶）；每 10 能量可开盲盒。")
    return lines


def safe_parse_dates(raw_dates):
    """容错解析日期列表：跳过非法项，避免脏数据导致整个命令崩溃。"""
    result = []
    for item in raw_dates:
        try:
            result.append(parse(item))
        except (ValueError, TypeError):
            continue
    return result


def cmd_status():
    today = date.today()
    yesterday = today - timedelta(days=1)
    data = load()
    dates = sorted(safe_parse_dates(data["dates"]))

    got_today = today in set(dates)
    got_yesterday = yesterday in set(dates)
    streak = current_streak(dates, today)

    streak_after = streak + 1 if not got_today else streak
    to_node = (CYCLE - streak_after % CYCLE) % CYCLE
    month_count = sum(1 for d in dates if d.year == today.year and d.month == today.month)

    lines = [f"Buddy 加油站签到状态（{today.isoformat()}）"]
    lines.append(f"今日签到：{'已领' if got_today else '未领'}")
    if not got_today and not got_yesterday:
        lines.append("断签预警：昨天也未领取，连签已中断；今天领取后将从 1 天重新开始。")
    elif not got_today:
        lines.append("断签预警：昨天已领、今天未领。今天务必领取，否则连签清零。")
    lines.append(f"当前连签：{streak} 天" + ("" if got_today else f"（今天领取后为 {streak_after} 天）"))
    if to_node == 0:
        lines.append(f"连签节点：已达 {CYCLE} 天整数节点，留意客户端发放的额外奖励。")
    else:
        lines.append(f"距下个 {CYCLE} 天节点还差：{to_node} 天")
    lines.append(f"本月已领：{month_count} 天")
    lines.append("")
    lines.extend(travel_lines(data, today))
    lines.append("")
    lines.extend(energy_lines(data))
    print("\n".join(lines))


def energy_lines(data):
    """能量与盲盒进度（数据为用户自行录入，非客户端实时值）。"""
    e = data.get("energy", 0)
    boxes = e // ENERGY_PER_BOX
    remain = e % ENERGY_PER_BOX
    to_next = ENERGY_PER_BOX - remain
    lines = ["── 能量 / 盲盒 ──"]
    lines.append(f"记录能量：{e} 点（本地录入，仅供参考，以客户端显示为准）")
    if boxes > 0:
        lines.append(f"可开盲盒：约 {boxes} 次 → 去 成长计划 开盲盒（每次消耗 10 能量）")
    else:
        lines.append(f"距下次盲盒：还差 {to_next} 点能量（每 10 点开一次）")
    lines.append("提示：能量主要来自成长计划任务（约每条 +5）；开盲盒可出积分/周边/限定 Buddy。")
    return lines


def cmd_energy_status():
    data = load()
    lines = ["能量与盲盒进度"]
    lines.extend(energy_lines(data))
    print("\n".join(lines))


def cmd_energy_set(args):
    if not args:
        print("用法：python3 checkin_tracker.py energy-set N  （N 为从客户端读取的当前能量整数）")
        sys.exit(1)
    try:
        value = int(args[0])
        if value < 0:
            raise ValueError
    except ValueError:
        print("能量值必须是非负整数，例如：energy-set 18")
        sys.exit(1)
    data = load()
    data["energy"] = value
    save(data)
    boxes = value // ENERGY_PER_BOX
    msg = f"已录入当前能量 {value} 点。"
    msg += f"可开盲盒约 {boxes} 次。" if boxes else f"距下次盲盒还差 {ENERGY_PER_BOX - value % ENERGY_PER_BOX} 点。"
    print(msg)


def cmd_energy_add(args):
    if not args:
        print("用法：python3 checkin_tracker.py energy-add N  （本次新增能量 N）")
        sys.exit(1)
    try:
        delta = int(args[0])
    except ValueError:
        print("新增能量必须是整数，例如：energy-add 5")
        sys.exit(1)
    data = load()
    data["energy"] = max(0, data.get("energy", 0) + delta)
    save(data)
    e = data["energy"]
    boxes = e // ENERGY_PER_BOX
    print(f"能量已更新为 {e} 点。" + (f"可开盲盒约 {boxes} 次。" if boxes else f"距下次盲盒还差 {ENERGY_PER_BOX - e % ENERGY_PER_BOX} 点。"))


def cmd_energy_open():
    data = load()
    e = data.get("energy", 0)
    if e < ENERGY_PER_BOX:
        print(f"记录能量仅 {e} 点，不足 {ENERGY_PER_BOX} 点。若已开盲盒，请用 energy-set 修正。")
        return
    data["energy"] = e - ENERGY_PER_BOX
    save(data)
    print(f"已记录开盲盒 1 次（-{ENERGY_PER_BOX} 能量），剩余 {data['energy']} 点。以客户端实际能量为准。")


def cmd_travel_status():
    today = date.today()
    data = load()
    lines = [f"喵喵旅行状态（{today.isoformat()}）"]
    lines.extend(travel_lines(data, today))
    print("\n".join(lines))


def cmd_checkin():
    today = date.today()
    data = load()
    s = set(data["dates"])
    if today.isoformat() in s:
        print(f"今日（{today.isoformat()}）签到记录已存在，无需重复登记。")
        return
    data["dates"].append(today.isoformat())
    data["dates"].sort()
    save(data)
    streak = current_streak(sorted(safe_parse_dates(data["dates"])), today)
    print(f"已记录今日（{today.isoformat()}）签到。当前连签 {streak} 天。")


def cmd_backfill(args):
    """补记历史签到日期（仅补漏记，拒绝未来日期）。"""
    today = date.today()
    if not args:
        print("用法：python3 checkin_tracker.py backfill YYYY-MM-DD [YYYY-MM-DD ...]")
        return
    data = load()
    s = set(data["dates"])
    added, skipped, rejected = [], [], []
    for a in args:
        try:
            d = parse(a)
        except (ValueError, TypeError):
            rejected.append(f"{a}（格式错误）")
            continue
        if d > today:
            rejected.append(f"{a}（未来日期，拒绝）")
            continue
        if d.isoformat() in s:
            skipped.append(a)
            continue
        data["dates"].append(d.isoformat())
        s.add(d.isoformat())
        added.append(a)
    if added:
        data["dates"].sort()
        save(data)
        streak = current_streak(sorted(safe_parse_dates(data["dates"])), today)
        print("已补记：" + "、".join(added) + f"。当前连签 {streak} 天。")
    if skipped:
        print("已存在跳过：" + "、".join(skipped))
    if rejected:
        print("未通过：" + "、".join(rejected))


def cmd_undo():
    today = date.today()
    data = load()
    if today.isoformat() not in data["dates"]:
        print("今日没有签到记录，无需撤销。")
        return
    data["dates"].remove(today.isoformat())
    save(data)
    print(f"已撤销今日（{today.isoformat()}）签到记录。")


def cmd_history():
    data = load()
    dates = sorted(data["dates"], reverse=True)
    if not dates:
        print("暂无签到记录。")
        return
    print("历史签到记录（最近在前）：")
    for d in dates:
        print("  " + d)
    print(f"共 {len(dates)} 天")


def cmd_travel_send():
    today = date.today()
    data = load()
    data["travel"]["sent"] = today.isoformat()
    data["travel"].pop("back", None)
    save(data)
    print(f"已记录今日（{today.isoformat()}）派出喵喵。约 1~4 小时后回来，记得接回领奖。")


def cmd_travel_back():
    today = date.today()
    data = load()
    if not data["travel"].get("sent"):
        print("没有派出记录，未登记接回。若已在客户端派出，请先执行 travel-send，再执行 travel-back。")
        return
    data["travel"]["back"] = today.isoformat()
    save(data)
    print(f"已记录今日（{today.isoformat()}）接回喵喵并领奖。")


def main():
    no_arg = {
        "status": cmd_status,
        "checkin": cmd_checkin,
        "undo": cmd_undo,
        "history": cmd_history,
        "travel-status": cmd_travel_status,
        "travel-send": cmd_travel_send,
        "travel-back": cmd_travel_back,
        "energy-status": cmd_energy_status,
        "energy-open": cmd_energy_open,
    }
    with_arg = {
        "energy-set": cmd_energy_set,
        "energy-add": cmd_energy_add,
        "backfill": cmd_backfill,
    }
    usage = "用法：python3 checkin_tracker.py {status|checkin|undo|history|backfill YYYY-MM-DD|travel-status|travel-send|travel-back|energy-status|energy-set N|energy-add N|energy-open}"
    if len(sys.argv) < 2:
        print(usage)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd in no_arg:
        no_arg[cmd]()
    elif cmd in with_arg:
        with_arg[cmd](sys.argv[2:])
    else:
        print(f"未知命令：{cmd}")
        print(usage)
        sys.exit(1)


if __name__ == "__main__":
    main()
