#!/usr/bin/env python3
"""WorkBuddy 积分每日闭环：签到 + 领旅行奖励 + 派猫猫 + 播报草稿。

这是 buddy-daily-loop 技能的执行入口，只做编排与解析，接口调用仍由
totorosir-workbuddy-score 的 buddy_station.py 完成。

退出码：0 成功 / 1 其他失败 / 2 登录态被加密 / 3 网络超时
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_STATION = Path.home() / ".workbuddy/skills/totorosir-workbuddy-score/scripts/buddy_station.py"
DEFAULT_PYTHON = Path("C:/Users/HP/.workbuddy/binaries/python/versions/3.13.12/python.exe")
DEFAULT_LOG = Path.home() / ".workbuddy/buddy-daily-loop/history.jsonl"

TIMEOUT = int(os.environ.get("BUDDY_TIMEOUT", "150"))
RETRIES = 1


def out(text: str = "") -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(text)


def resolve_python() -> str:
    env = os.environ.get("BUDDY_PYTHON")
    if env and Path(env).exists():
        return env
    if DEFAULT_PYTHON.exists():
        return str(DEFAULT_PYTHON)
    return sys.executable


def resolve_station() -> Path:
    env = os.environ.get("BUDDY_STATION_SCRIPT")
    return Path(env) if env else DEFAULT_STATION


def run_station(python: str, station: Path, extra: list[str]) -> tuple[int, str, bool]:
    """执行一次 checkin --travel-auto。返回 (退出码, 合并输出, 是否超时)。"""
    cmd = [python, str(station), "checkin", "--travel-auto", *extra]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), False
    except subprocess.TimeoutExpired as exc:
        partial = ""
        for stream in (exc.stdout, exc.stderr):
            if stream:
                partial += stream if isinstance(stream, str) else stream.decode("utf-8", "replace")
        return 124, partial, True


def grab(text: str, label: str) -> str | None:
    """取 '<label>：值' 一行的值，容忍全角/半角冒号与行首缩进。"""
    pattern = re.compile(rf"^[ \t]*{re.escape(label)}[ \t]*[：:][ \t]*(.+?)[ \t]*$", re.M)
    match = pattern.search(text)
    return match.group(1).strip() if match else None


def to_int(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"-?\d+", value.replace(",", ""))
    return int(match.group()) if match else None


def parse_auto_actions(text: str) -> list[str]:
    """只取「自动执行：」区块下的 · 条目。

    成长任务列表同样用 · 开头，若不限定区块会把任务误判成已执行动作。
    """
    lines = text.splitlines()
    actions: list[str] = []
    for idx, line in enumerate(lines):
        if re.match(r"^[ \t]*自动执行[ \t]*[：:]\s*$", line):
            for nxt in lines[idx + 1 :]:
                item = nxt.strip()
                if not item or not item.startswith("·"):
                    break
                actions.append(item.lstrip("· ").strip())
            break
    return actions


def parse(text: str) -> dict:
    data: dict = {}

    data["signin_result"] = grab(text, "签到结果")
    data["balance"] = to_int(grab(text, "积分余额（总积分）") or grab(text, "积分余额"))
    data["today"] = grab(text, "今日记录")

    month_line = grab(text, "活跃地图（本月）")
    if month_line:
        m = re.search(r"本月已记录\s*(\d+)\s*天[，,]\s*累计\s*(\d+)\s*天", month_line)
        if m:
            data["month_days"], data["total_days"] = int(m.group(1)), int(m.group(2))

    week_line = grab(text, "本周进度")
    if week_line:
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*天", week_line)
        if m:
            data["week_done"], data["week_total"] = int(m.group(1)), int(m.group(2))
        rest = re.search(r"还差\s*(\d+)\s*天", week_line)
        data["week_gap"] = int(rest.group(1)) if rest else None

    data["streak"] = grab(text, "连续登录")
    data["period"] = grab(text, "本期活动")
    data["activity_span"] = grab(text, "活动周期")
    data["days_left"] = to_int(grab(text, "活动剩余"))

    remain = grab(text, "活动剩余")
    if remain:
        m = re.search(r"若全勤预计再得\s*(\d+)\s*分", remain)
        data["forecast"] = int(m.group(1)) if m else None

    data["claim_status"] = grab(text, "领取状态")
    data["growth_level"] = to_int(grab(text, "成长等级"))
    data["growth_progress"] = grab(text, "成长进度")
    data["buddy"] = grab(text, "当前 Buddy")

    data["travel_status"] = grab(text, "旅行状态")
    data["destination"] = grab(text, "当前地点")
    data["travel_eta"] = grab(text, "到达倒计时")
    data["travel_reward"] = to_int(grab(text, "可领积分"))
    data["travel_cap"] = grab(text, "今日派遣")

    data["auto_actions"] = parse_auto_actions(text)

    return data


def read_last(log_path: Path) -> dict | None:
    if not log_path.exists():
        return None
    last = None
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            last = json.loads(line)
        except json.JSONDecodeError:
            continue
    return last


def classify(rc: int, text: str, timed_out: bool) -> tuple[int, str]:
    if "$wbEncrypted" in text or ("accessToken" in text and "加密" in text):
        return 2, "encrypted"
    if timed_out or rc == 124:
        return 3, "timeout"
    if rc == 0:
        return 0, "ok"
    return 1, "error"


def compare_prev(prev: dict | None) -> str:
    """环比文案。上次运行不是昨天时，不做差值比较——中间漏跑几天会把累计差值说成单日变化。"""
    if not prev:
        return ""
    last_date = prev.get("date")
    if not last_date:
        return ""
    try:
        last = datetime.strptime(str(last_date), "%Y-%m-%d").date()
    except ValueError:
        return ""
    today = datetime.now().date()
    gap = (today - last).days
    if gap == 0:
        return "（今日已跑过一次）"
    if gap == 1:
        return "（较昨日）"
    return f"（距上次运行 {gap} 天，{last_date}）"


def broadcast(data: dict, prev: dict | None, code: str) -> str:
    balance = data.get("balance")
    prev_note = compare_prev(prev)
    delta = None
    if balance is not None and prev and isinstance(prev.get("balance"), int) and prev_note in ("（较昨日）", "（今日已跑过一次）"):
        delta = balance - prev["balance"]

    lines = []
    if balance is not None:
        if delta is not None:
            delta_txt = f"（较上次 {delta:+d}）"
        else:
            delta_txt = prev_note
        lines.append(f"积分余额：{balance} 分{delta_txt}")
    else:
        lines.append("积分余额：未打印")

    today_txt = data.get("today") or "未打印"
    month_days = data.get("month_days")
    if "已记录" in today_txt and month_days == 0:
        today_txt += "（自然月/自然周已归零，非断签）"
    lines.append(f"今日记录：{today_txt}")

    if data.get("streak"):
        lines.append(f"连续登录：{data['streak']}")
    else:
        lines.append("连续登录：未打印")

    gap_parts = []
    if data.get("week_done") is not None:
        gap_parts.append(f"本周 {data['week_done']}/{data.get('week_total', 7)} 天，还差 {data.get('week_gap')} 天满勤")
    if data.get("days_left") is not None:
        tail = f"全勤预计再得 {data['forecast']} 分" if data.get("forecast") is not None else "预计可得积分未打印"
        gap_parts.append(f"活动剩余 {data['days_left']} 天，{tail}")
    lines.append("下一档缺口：" + ("；".join(gap_parts) if gap_parts else "未打印"))

    claimed = [a for a in data.get("auto_actions", []) if "领取" in a]
    sent = [a for a in data.get("auto_actions", []) if "派出" in a]
    skipped = [a for a in data.get("auto_actions", []) if "跳过" in a]

    # 旅行状态是签到前的快照；若本次刚派出新行程，用派出结果覆盖，避免同一次输出里新旧状态混排。
    travel = [data.get("travel_status") or "未打印"]
    dispatched = False
    if sent and "旅行中" not in travel[0]:
        loc = re.search(r"前往【(.+?)】", sent[0])
        travel[0] = f"已出发（{loc.group(1)}）" if loc else "已出发"
        dispatched = True
    if data.get("destination") and not (dispatched and data["destination"] in travel[0]):
        travel.append(f"地点 {data['destination']}")
    if data.get("travel_eta"):
        travel.append(f"倒计时 {data['travel_eta']}")
    if data.get("travel_reward") is not None:
        travel.append(f"可领积分 {data['travel_reward']} 分")
    if data.get("travel_cap"):
        travel.append(data["travel_cap"])
    lines.append("旅行：" + "｜".join(travel))

    result_parts = [
        claimed[0] if claimed else "无奖励可领",
        sent[0] if sent else (skipped[0] if skipped else (data.get("travel_cap") or "未派遣")),
    ]
    lines.append("本次自动执行：" + "｜".join(result_parts))

    if code != "ok":
        lines.append("")
        lines.append("⚠️ 本次执行未完整完成，见下方说明。")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="WorkBuddy 积分每日闭环")
    parser.add_argument("--json", action="store_true", help="只输出结构化 JSON")
    parser.add_argument("--no-log", action="store_true", help="不写入历史台账")
    parser.add_argument("--raw", action="store_true", help="附带原始输出")
    parser.add_argument("--no-retry", action="store_true", help="超时不重试")
    args = parser.parse_args()

    python = resolve_python()
    station = resolve_station()
    if not station.exists():
        out(f"未找到 buddy_station.py：{station}")
        out("请先安装 totorosir-workbuddy-score 技能，或用 BUDDY_STATION_SCRIPT 指定路径。")
        return 1

    attempts = 1 if args.no_retry else 1 + RETRIES
    rc, text, timed_out = 1, "", False
    for i in range(attempts):
        rc, text, timed_out = run_station(python, station, [])
        code_num, code = classify(rc, text, timed_out)
        if code_num in (0, 2):
            break
        if code_num == 1 and i + 1 < attempts and "timeout" in text.lower():
            continue
        if code_num == 3 and i + 1 < attempts:
            continue
        break

    code_num, code = classify(rc, text, timed_out)
    data = parse(text)
    log_path = Path(os.environ.get("BUDDY_DAILY_LOG", DEFAULT_LOG))
    prev = read_last(log_path)

    if args.json:
        payload = {
            "code": code,
            "exit_code": code_num,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
            "data": data,
            "previous_balance": prev.get("balance") if prev else None,
        }
        out(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        out(broadcast(data, prev, code))
        if code == "encrypted":
            out("")
            out("说明：客户端把 auth.accessToken 加密成 $wbEncrypted 信封，脚本读不到明文登录态。"
                "需要更新技能或换回明文登录态的客户端版本；本次未做任何写入，也未尝试解密。")
        elif code == "timeout":
            out("")
            out(f"说明：请求超时（已重试 {attempts - 1} 次）。签到接口幂等，稍后重跑即可补上；"
                "上面的数据来自本次已成功拉到的部分。")
        elif code == "error":
            out("")
            out(f"说明：命令以退出码 {rc} 结束，未执行任何兑换/抽奖操作。关键输出：")
            tail = [ln for ln in text.splitlines() if ln.strip()][-6:]
            out("\n".join(tail) or "(无输出)")
        if args.raw:
            out("")
            out("--- 原始输出 ---")
            out(text.rstrip())

    if code == "ok" and not args.no_log:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "at": datetime.now().strftime("%H:%M"),
            "balance": data.get("balance"),
            "month_days": data.get("month_days"),
            "signin": data.get("signin_result"),
            "destination": data.get("destination"),
            "travel_status": data.get("travel_status"),
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    return code_num


if __name__ == "__main__":
    sys.exit(main())
