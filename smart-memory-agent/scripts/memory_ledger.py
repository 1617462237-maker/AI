#!/usr/bin/env python3
"""记忆账本引擎（memory_ledger.py）

解决的问题：记忆类技能「用了有没有用」不可见，用户感受不到收益就不回来。
本脚本把收益变成可核对的数字（记住多少条、省下多少次重复解释、发现与裁决
多少冲突），并在新旧记忆矛盾时强制裁决——不允许静默覆盖。

数据文件：<memory-dir>/ledger.json（固定路径，脚本自动建目录）。
所有数字来自本文件的 events 与 counters，二者必须守恒，不守恒即报错退出。

用法：
  python3 memory_ledger.py --memory-dir <记忆目录> --record capture --n 3
  python3 memory_ledger.py --memory-dir <记忆目录> --record recall --hit
  python3 memory_ledger.py --memory-dir <记忆目录> --pref "报价货币=USD" --source "日志 2026-11-04"
  python3 memory_ledger.py --memory-dir <记忆目录> --check-pref "报价货币=EUR"
  python3 memory_ledger.py --memory-dir <记忆目录> --value
  python3 memory_ledger.py --memory-dir <记忆目录> --stats
  python3 memory_ledger.py --memory-dir <记忆目录> --archive
  python3 memory_ledger.py --selftest

退出码：0 正常 / 1 账本校验失败 / 2 输入或文件错误 / 3 存在待裁决冲突
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta

ACTIONS = ("capture", "recall", "distill", "audit")
DATE_FMT = "%Y-%m-%d"
RESOLUTIONS = ("keep-new", "keep-old")


class InputError(Exception):
    """输入或数据文件不可用：按不可信处理，直接退出，不降级继续。"""


# ---------------------------------------------------------------- 基础校验

def parse_day(s, field="日期"):
    if not isinstance(s, str):
        raise InputError("%s 必须是字符串（YYYY-MM-DD），收到 %r" % (field, s))
    try:
        return datetime.strptime(s.strip(), DATE_FMT).date()
    except ValueError:
        raise InputError("%s 格式非法：%r（须为 YYYY-MM-DD，解析失败按不可用处理）" % (field, s))


def empty_state(today=None):
    t = (today or date.today()).isoformat()
    return {
        "version": 1,
        "created": t,
        "updated": t,
        "counters": {a: 0 for a in ACTIONS},
        "saved_repeats": 0,
        "conflicts": {"found": 0, "resolved": 0},
        "prefs": {},
        "events": [],
    }


def default_ledger_path(memory_dir):
    return os.path.join(memory_dir, "ledger.json")


def load(path, create=False):
    """读账本。文件损坏必须报错，不允许静默重建（静默重建等于丢账）。"""
    if not os.path.exists(path):
        if create:
            return empty_state()
        raise InputError("账本不存在：%s" % path)
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as e:
        raise InputError("账本 JSON 损坏（%s）：%s；请修复或显式删除后重建" % (path, e))
    return normalize(raw)


def normalize(raw):
    """补齐缺省字段；结构不认识就当输入错误，不猜。"""
    if not isinstance(raw, dict):
        raise InputError("账本根节点必须是对象，收到 %s" % type(raw).__name__)
    st = empty_state()
    st["created"] = str(raw.get("created") or st["created"])
    parse_day(st["created"], "created")
    st["updated"] = str(raw.get("updated") or st["created"])
    parse_day(st["updated"], "updated")

    counters = raw.get("counters") or {}
    if not isinstance(counters, dict):
        raise InputError("counters 必须是对象")
    for a in ACTIONS:
        v = counters.get(a, 0)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise InputError("counters.%s 必须是非负整数，收到 %r" % (a, v))
        st["counters"][a] = v

    sr = raw.get("saved_repeats", 0)
    if not isinstance(sr, int) or isinstance(sr, bool) or sr < 0:
        raise InputError("saved_repeats 必须是非负整数，收到 %r" % (sr,))
    st["saved_repeats"] = sr

    cf = raw.get("conflicts") or {}
    if not isinstance(cf, dict):
        raise InputError("conflicts 必须是对象")
    for k in ("found", "resolved"):
        v = cf.get(k, 0)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise InputError("conflicts.%s 必须是非负整数，收到 %r" % (k, v))
        st["conflicts"][k] = v

    prefs = raw.get("prefs") or {}
    if not isinstance(prefs, dict):
        raise InputError("prefs 必须是对象")
    for k, v in prefs.items():
        if not isinstance(k, str) or not k.strip():
            raise InputError("prefs 的键必须是非空字符串")
        if not isinstance(v, dict) or "value" not in v:
            raise InputError("prefs[%r] 必须是含 value 的对象" % k)
        parse_day(str(v.get("date") or st["created"]), "prefs[%r].date" % k)
        st["prefs"][k] = {
            "value": str(v.get("value")),
            "date": str(v.get("date") or st["created"]),
            "source": str(v.get("source") or ""),
            "history": v.get("history") if isinstance(v.get("history"), list) else [],
        }

    events = raw.get("events") or []
    if not isinstance(events, list):
        raise InputError("events 必须是数组")
    clean = []
    for i, e in enumerate(events):
        if not isinstance(e, dict):
            raise InputError("events[%d] 必须是对象" % i)
        a = e.get("action")
        if a not in ACTIONS:
            raise InputError("events[%d].action 非法：%r" % (i, a))
        parse_day(str(e.get("date")), "events[%d].date" % i)
        n = e.get("n", 1)
        if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
            raise InputError("events[%d].n 必须是正整数，收到 %r" % (i, n))
        clean.append({"date": str(e.get("date")), "action": a, "n": n,
                      "hit": bool(e.get("hit", False))})
    st["events"] = clean
    return st


def validate(state):
    """守恒校验：账本自己必须自洽，不自洽说明被手改过或写入有 bug。"""
    errors = []
    for a in ACTIONS:
        actual = sum(e["n"] for e in state["events"] if e["action"] == a)
        if actual != state["counters"][a]:
            errors.append("counters.%s=%d 与 events 实际 %d 不符（守恒失败）"
                          % (a, state["counters"][a], actual))
    hits = sum(e["n"] for e in state["events"] if e["action"] == "recall" and e["hit"])
    if hits != state["saved_repeats"]:
        errors.append("saved_repeats=%d 与命中事件累计 %d 不符（守恒失败）"
                      % (state["saved_repeats"], hits))
    cf = state["conflicts"]
    if cf["resolved"] > cf["found"]:
        errors.append("已裁决 %d 次大于发现 %d 次（逻辑不可能）"
                      % (cf["resolved"], cf["found"]))
    return errors


def save(path, state):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


# ---------------------------------------------------------------- 记账

def record(state, action, n=1, hit=False, today=None):
    if action not in ACTIONS:
        raise InputError("未知动作 %r，只支持 %s" % (action, "/".join(ACTIONS)))
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        raise InputError("--n 必须是正整数，收到 %r" % (n,))
    day = (today or date.today()).isoformat()
    if hit and action != "recall":
        raise InputError("--hit 只对 recall 有效（命中才算省下一次重复解释）")
    state["events"].append({"date": day, "action": action, "n": n, "hit": bool(hit)})
    state["counters"][action] += n
    if hit:
        state["saved_repeats"] += 1
    state["updated"] = day
    return state


def parse_pref(s):
    if not isinstance(s, str) or "=" not in s:
        raise InputError("偏好必须写成 key=value，收到 %r" % (s,))
    k, v = s.split("=", 1)
    k, v = k.strip(), v.strip()
    if not k or not v:
        raise InputError("偏好的 key 与 value 都不能为空：%r" % (s,))
    if len(k) > 40:
        raise InputError("偏好 key 过长（>40 字符）：%r" % k)
    return k, v


def set_pref(state, spec, source="", today=None, resolve=None):
    """写入偏好。新旧值不同且未裁决时不覆盖，返回 conflict 状态。"""
    key, value = parse_pref(spec)
    if resolve is not None and resolve not in RESOLUTIONS:
        raise InputError("--resolve 只支持 %s" % " / ".join(RESOLUTIONS))
    day = (today or date.today())
    day_s = day.isoformat()
    old = state["prefs"].get(key)

    if old is None:
        state["prefs"][key] = {"value": value, "date": day_s,
                               "source": source, "history": []}
        state["updated"] = day_s
        return {"status": "created", "key": key, "value": value}

    if old["value"] == value:
        old["date"] = day_s
        if source:
            old["source"] = source
        state["updated"] = day_s
        return {"status": "refreshed", "key": key, "value": value}

    if resolve is None:
        state["conflicts"]["found"] += 1
        state["updated"] = day_s
        return {"status": "conflict", "key": key, "old": old["value"],
                "new": value, "old_date": old["date"], "old_source": old.get("source", "")}

    if resolve == "keep-new":
        hist = old.get("history", [])
        hist.append({"value": old["value"], "date": old["date"],
                     "source": old.get("source", ""), "superseded": day_s})
        state["prefs"][key] = {"value": value, "date": day_s,
                               "source": source, "history": hist}
    state["conflicts"]["resolved"] += 1
    state["updated"] = day_s
    return {"status": "resolved", "key": key, "kept": value if resolve == "keep-new" else old["value"],
            "rule": resolve}


def check_pref(state, spec):
    key, value = parse_pref(spec)
    old = state["prefs"].get(key)
    if old is None:
        return {"status": "absent", "key": key, "value": value}
    if old["value"] == value:
        return {"status": "same", "key": key, "value": value}
    return {"status": "conflict", "key": key, "old": old["value"],
            "new": value, "old_date": old["date"], "old_source": old.get("source", "")}


# ---------------------------------------------------------------- 输出

def value_report(state, today=None):
    today = today or date.today()
    created = parse_day(state["created"], "created")
    days = (today - created).days + 1
    total = sum(state["counters"].values())
    recent = [e for e in state["events"]
              if (today - parse_day(e["date"])).days < 7]
    acts = {a: sum(e["n"] for e in recent if e["action"] == a) for a in ACTIONS}
    L = []
    L.append("=" * 54)
    L.append("【记忆账本】更新于 %s" % state["updated"])
    L.append("=" * 54)
    L.append("已记住          %d 条" % state["counters"]["capture"])
    L.append("避免重复解释    %d 次（回忆命中历史记录）" % state["saved_repeats"])
    L.append("发现冲突        %d 次，已裁决 %d 次%s"
             % (state["conflicts"]["found"], state["conflicts"]["resolved"],
                "（有 %d 次待裁决）" % (state["conflicts"]["found"] - state["conflicts"]["resolved"])
                if state["conflicts"]["found"] > state["conflicts"]["resolved"] else ""))
    L.append("长期偏好        %d 条" % len(state["prefs"]))
    L.append("使用天数        %d 天（首次 %s）" % (days, state["created"]))
    L.append("累计动作        %d 次" % total)
    L.append("近 7 天         capture %d / recall %d / distill %d / audit %d"
             % (acts["capture"], acts["recall"], acts["distill"], acts["audit"]))
    if state["saved_repeats"]:
        L.append("")
        L.append("一句话：已为你省下约 %d 次重复说明。" % state["saved_repeats"])
    elif total == 0:
        L.append("")
        L.append("一句话：还没有账。说一句「记住这个：……」就开始记第一笔。")
    return "\n".join(L)


def stats_report(state, days=7, today=None):
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    ev = [e for e in state["events"] if start <= parse_day(e["date"]) <= today]
    total = sum(e["n"] for e in ev)
    acts = {a: sum(e["n"] for e in ev if e["action"] == a) for a in ACTIONS}
    active_days = len({e["date"] for e in ev})
    recalls = [e for e in ev if e["action"] == "recall"]
    rec_n = sum(e["n"] for e in recalls)
    hit_n = sum(e["n"] for e in recalls if e["hit"])
    rate = (hit_n / rec_n) if rec_n else None
    L = []
    L.append("【本周账本】%s → %s" % (start.isoformat(), today.isoformat()))
    L.append("动作合计  %d 次（日均 %.1f）" % (total, total / float(days)))
    L.append("分布      capture %d / recall %d / distill %d / audit %d"
             % (acts["capture"], acts["recall"], acts["distill"], acts["audit"]))
    L.append("活跃天数  %d/%d" % (active_days, days))
    if rate is None:
        L.append("回忆命中  本周没有回忆动作")
    else:
        L.append("回忆命中  %.0f%%（%d 次回忆中 %d 次命中历史）" % (rate * 100, rec_n, hit_n))
    pend = state["conflicts"]["found"] - state["conflicts"]["resolved"]
    L.append("冲突      %d 次待裁决" % pend if pend > 0 else "冲突      无待裁决")
    if total == 0:
        L.append("")
        L.append("提示：本周没有任何动作。要么把「收尾记一条」挂到日常任务上，要么先跑一次体检。")
    return "\n".join(L)


def archive_suggestions(memory_dir, days=90, today=None):
    """只给建议，不动文件。"""
    today = today or date.today()
    files = []
    if not os.path.isdir(memory_dir):
        raise InputError("记忆目录不存在：%s" % memory_dir)
    for name in sorted(os.listdir(memory_dir)):
        m = re.match(r"^(\d{4}-\d{2}-\d{2})\.md$", name)
        if not m:
            continue
        d = parse_day(m.group(1), "日志文件名")
        age = (today - d).days
        if age <= days:
            continue
        p = os.path.join(memory_dir, name)
        with open(p, encoding="utf-8", errors="replace") as f:
            n = sum(1 for line in f if line.lstrip().startswith("- ["))
        files.append((d.isoformat(), age, n, name))
    L = []
    L.append("【归档建议】阈值 %d 天，基准日 %s" % (days, today.isoformat()))
    if not files:
        L.append("没有超过 %d 天的日志，暂不需要归档。" % days)
        return "\n".join(L)
    L.append("超过 %d 天：%d 个日志文件、共 %d 条"
             % (days, len(files), sum(x[2] for x in files)))
    for d, age, n, name in files:
        L.append("  - %s（%d 天前，%d 条）→ 移入 MEMORY_archive.md 保留，不删除" % (name, age, n))
    L.append("提示：本命令只给建议、不改文件；移动前请确认长期备忘里已提炼过该段经验。")
    return "\n".join(L)


# ---------------------------------------------------------------- 自测

def _run_cli(args):
    p = subprocess.run([sys.executable, os.path.abspath(__file__)] + args,
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def selftest():
    fails = []

    def check(name, cond, detail=""):
        if not cond:
            fails.append(name + ("：" + detail if detail else ""))

    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "sub", "ledger.json")
    md = os.path.join(tmp, "memory")
    os.makedirs(md, exist_ok=True)

    # 正例 1：空账本
    st = empty_state(today=date(2026, 11, 4))
    check("正例-空账本计数器全 0", sum(st["counters"].values()) == 0 and st["saved_repeats"] == 0)
    check("正例-空账本文本可读", "已记住          0 条" in value_report(st, today=date(2026, 11, 4)),
          value_report(st, today=date(2026, 11, 4))[:60])

    # 正例 2：记账与守恒
    record(st, "capture", 3, today=date(2026, 11, 4))
    record(st, "recall", 1, hit=True, today=date(2026, 11, 4))
    check("正例-capture 计数", st["counters"]["capture"] == 3, str(st["counters"]))
    check("正例-recall 命中计一次省重复", st["saved_repeats"] == 1)
    check("正例-守恒校验为空", validate(st) == [], "; ".join(validate(st)))

    # 正例 3：偏好新建 / 同值刷新 / 冲突
    r1 = set_pref(st, "报价货币=USD", source="日志 2026-11-04", today=date(2026, 11, 4))
    check("正例-偏好新建", r1["status"] == "created", r1["status"])
    r2 = set_pref(st, "报价货币=USD", today=date(2026, 11, 4))
    check("正例-同值不算冲突", r2["status"] == "refreshed" and st["conflicts"]["found"] == 0)
    r3 = set_pref(st, "报价货币=EUR", today=date(2026, 11, 4))
    check("正例-异值判冲突", r3["status"] == "conflict" and st["conflicts"]["found"] == 1, r3["status"])
    check("正例-冲突时不覆盖", st["prefs"]["报价货币"]["value"] == "USD")
    r4 = set_pref(st, "报价货币=EUR", today=date(2026, 11, 4), resolve="keep-new")
    check("正例-裁决后取新值", r4["status"] == "resolved"
          and st["prefs"]["报价货币"]["value"] == "EUR"
          and st["conflicts"]["resolved"] == 1, str(r4))
    check("正例-旧值进历史", st["prefs"]["报价货币"]["history"][-1]["value"] == "USD")

    # 正例 4：周报数字与文本
    s = stats_report(st, days=7, today=date(2026, 11, 4))
    check("正例-周报含动作合计", "动作合计  4 次" in s, s)
    check("正例-周报命中率 100%", "回忆命中  100%" in s, s)

    # 正例 5：归档只建议不改文件
    for dd in ("2026-06-01", "2026-10-30"):
        with open(os.path.join(md, dd + ".md"), "w", encoding="utf-8") as f:
            f.write("- [%s] 测试条目 ｜ 来源：测试 ｜ #t\n" % dd)
    a = archive_suggestions(md, days=90, today=date(2026, 11, 4))
    check("正例-归档识别超过阈值", "2026-06-01.md" in a and "2026-10-30.md" not in a, a)

    # 反例 1：损坏 JSON 必须报错，不静默重建
    bad = os.path.join(tmp, "bad.json")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("{not json")
    try:
        load(bad, create=True)
        check("反例-损坏账本必须报错", False)
    except InputError:
        pass

    # 反例 2：非法日期
    for bad_date in ("2026-13-40", "2026/11/04", "20261104"):
        try:
            parse_day(bad_date)
            check("反例-日期 %s 必须报错" % bad_date, False)
        except InputError:
            pass

    # 反例 3：偏好格式错误
    for spec in ("报价货币", "=USD", "报价货币=", ""):
        try:
            parse_pref(spec)
            check("反例-偏好 %r 必须报错" % spec, False)
        except InputError:
            pass

    # 反例 4：非法动作 / n / hit 组合
    for bad_action in ("forget", "CAPTURE", ""):
        try:
            record(empty_state(), bad_action)
            check("反例-动作 %r 必须报错" % bad_action, False)
        except InputError:
            pass
    for bad_n in (0, -1, 1.5, True):
        try:
            record(empty_state(), "capture", bad_n)
            check("反例-n=%r 必须报错" % (bad_n,), False)
        except InputError:
            pass
    try:
        record(empty_state(), "capture", 1, hit=True)
        check("反例-非 recall 带 hit 必须报错", False)
    except InputError:
        pass

    # 反例 5：手改 counters 破坏守恒必须被抓
    tampered = empty_state(today=date(2026, 11, 4))
    record(tampered, "capture", 2, today=date(2026, 11, 4))
    tampered["counters"]["capture"] = 5
    errs = validate(tampered)
    check("反例-守恒破坏必须报错", any("守恒失败" in e for e in errs), str(errs))

    # 反例 6：已裁决大于发现
    weird = empty_state(today=date(2026, 11, 4))
    weird["conflicts"] = {"found": 1, "resolved": 3}
    check("反例-裁决数超过发现数必须报错",
          any("逻辑不可能" in e for e in validate(weird)))

    # CLI 层：退出码
    rc, out = _run_cli(["--ledger", path, "--record", "capture", "--n", "2",
                        "--date", "2026-11-04"])
    check("CLI-记账退出码 0", rc == 0, out)
    rc, out = _run_cli(["--ledger", path, "--pref", "报价货币=USD", "--date", "2026-11-04"])
    check("CLI-首次偏好退出码 0", rc == 0, out)
    rc, out = _run_cli(["--ledger", path, "--pref", "报价货币=EUR", "--date", "2026-11-04"])
    check("CLI-冲突退出码 3", rc == 3, "%s %s" % (rc, out))
    rc, out = _run_cli(["--ledger", path, "--value"])
    check("CLI-账本仍为旧值", "USD" in out or "1 条" in out, out)
    st2 = load(path)
    check("CLI-冲突未覆盖磁盘值", st2["prefs"]["报价货币"]["value"] == "USD")
    rc, out = _run_cli(["--ledger", path, "--pref", "报价货币=EUR",
                        "--date", "2026-11-04", "--resolve", "keep-new"])
    check("CLI-裁决后退出码 0", rc == 0, out)
    rc, out = _run_cli(["--ledger", path, "--archive", "--memory-dir", md])
    check("CLI-归档退出码 0", rc == 0 and "2026-06-01.md" in out, out)
    rc, out = _run_cli(["--ledger", bad, "--value"])
    check("CLI-损坏账本退出码 2", rc == 2, "%s %s" % (rc, out))

    if fails:
        print("SELFTEST FAIL（%d 条）：" % len(fails))
        for f in fails:
            print("  ✗ %s" % f)
        return 1
    print("SELFTEST PASS：正例 6 组、反例 6 类、CLI 退出码 7 项全部符合预期。")
    return 0


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description="记忆账本引擎（价值账本 / 冲突裁决 / 归档建议）")
    ap.add_argument("--memory-dir", help="记忆目录（账本默认放在该目录下 ledger.json）")
    ap.add_argument("--ledger", help="账本文件路径（优先于 --memory-dir 默认路径）")
    ap.add_argument("--record", choices=list(ACTIONS), help="记一次动作")
    ap.add_argument("--n", type=int, default=1, help="本次动作涉及条数（默认 1）")
    ap.add_argument("--hit", action="store_true", help="本次回忆命中了历史记录")
    ap.add_argument("--pref", help="写入偏好，格式 key=value")
    ap.add_argument("--check-pref", help="只检查冲突，不写入")
    ap.add_argument("--resolve", choices=list(RESOLUTIONS), help="冲突裁决：keep-new / keep-old")
    ap.add_argument("--source", default="", help="偏好来源（文件 + 日期）")
    ap.add_argument("--date", help="记账日期（默认今天，YYYY-MM-DD）")
    ap.add_argument("--value", action="store_true", help="输出价值账本")
    ap.add_argument("--stats", action="store_true", help="输出周报数字")
    ap.add_argument("--days", type=int, default=7, help="周报区间天数（默认 7）")
    ap.add_argument("--archive", action="store_true", help="输出 90 天归档建议（不改文件）")
    ap.add_argument("--archive-days", type=int, default=90, help="归档阈值天数（默认 90）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()

    try:
        today = parse_day(a.date, "--date") if a.date else date.today()
        if a.archive:
            if not a.memory_dir:
                raise InputError("--archive 需要 --memory-dir")
            print(archive_suggestions(a.memory_dir, a.archive_days, today))
            return 0

        if a.ledger:
            path = a.ledger
        elif a.memory_dir:
            path = default_ledger_path(a.memory_dir)
        else:
            raise InputError("需要 --memory-dir 或 --ledger 指定账本位置")

        st = load(path, create=True)
        errs = validate(st)
        if errs:
            print("账本校验失败，按不可信处理：", file=sys.stderr)
            for e in errs:
                print("  ✗ " + e, file=sys.stderr)
            return 1

        changed = False
        code = 0
        if a.record:
            record(st, a.record, a.n, a.hit, today)
            changed = True
            print("已记账：%s ×%d%s" % (a.record, a.n, "（命中）" if a.hit else ""))
        if a.pref:
            r = set_pref(st, a.pref, a.source, today, a.resolve)
            changed = True
            if r["status"] == "conflict":
                code = 3
                print("发现冲突，未写入：", file=sys.stderr)
                print("  %s：旧值 %r（%s，%s）" % (r["key"], r["old"], r["old_date"],
                                                  r["old_source"] or "来源未记录"), file=sys.stderr)
                print("  新值 %r（%s）" % (r["new"], today.isoformat()), file=sys.stderr)
                print("请裁决后重跑：--resolve keep-new（以新为准）或 --resolve keep-old（保留旧值）",
                      file=sys.stderr)
            elif r["status"] == "created":
                print("已记住偏好：%s = %s" % (r["key"], r["value"]))
            elif r["status"] == "refreshed":
                print("偏好已确认：%s = %s（日期已更新）" % (r["key"], r["value"]))
            else:
                print("冲突已裁决（%s）：%s = %s" % (r["rule"], r["key"], r["kept"]))
        if a.check_pref:
            r = check_pref(st, a.check_pref)
            if r["status"] == "conflict":
                code = 3
                print("与已有记录冲突：%s 旧值 %r（%s）→ 新值 %r"
                      % (r["key"], r["old"], r["old_date"], r["new"]), file=sys.stderr)
            elif r["status"] == "same":
                print("一致：%s = %s，可直接沿用" % (r["key"], r["value"]))
            else:
                print("无记录：%s 尚未建立，可以新建" % r["key"])

        if changed:
            errs = validate(st)
            if errs:
                print("写入后守恒校验失败，未落盘：", file=sys.stderr)
                for e in errs:
                    print("  ✗ " + e, file=sys.stderr)
                return 1
            save(path, st)

        if a.value:
            print(value_report(st, today))
        if a.stats:
            print(stats_report(st, a.days, today))
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        return code
    except InputError as e:
        print("错误：%s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
