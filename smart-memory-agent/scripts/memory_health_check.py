#!/usr/bin/env python3
"""记忆健康度体检（memory_health_check.py）

直接扫描真实记忆目录（默认 <root>/.workbuddy/memory 与跨项目备忘），
输出评分、五项指标与可执行的整改清单。无需用户手工准备 JSON。

用法：
  python3 memory_health_check.py --root <工作区目录>
  python3 memory_health_check.py --memory-dir <记忆目录> [--memo <文件>] [--global-memo <文件>]
  python3 memory_health_check.py --root <目录> --json --strict
  python3 memory_health_check.py --demo
  python3 memory_health_check.py --selftest

退出码：0 = 正常（含「未建档」：目录不存在也正常出报告）；1 = --strict 下评分低于 70；
        2 = 输入问题（路径存在但不是目录）
"""

import argparse
import contextlib
import io
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime

DEFAULT_MAX_CHARS = 3000
DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
ENTRY_RE = re.compile(r"^\s*[-*]\s+(.*)$")
TAG_RE = re.compile(r"#([\w\u4e00-\u9fa5-]+)")

# 指标阈值：excellent / good，超出即 poor
THRESHOLDS = {
    "freshness_days": {"excellent": 7, "good": 30, "unit": "天"},
    "dup_rate": {"excellent": 0.05, "good": 0.20, "unit": "比例"},
    "memo_usage": {"excellent": 0.70, "good": 0.95, "unit": "比例"},
    "undated_rate": {"excellent": 0.05, "good": 0.20, "unit": "比例"},
    "tag_rate": {"excellent": 0.70, "good": 0.40, "unit": "比例", "reverse": True},
}


def _norm(text):
    return re.sub(r"[\s\W_]+", "", str(text)).lower()


def _level(key, value):
    t = THRESHOLDS[key]
    if t.get("reverse"):  # 越大越好
        if value >= t["excellent"]:
            return "excellent"
        return "good" if value >= t["good"] else "poor"
    if value <= t["excellent"]:
        return "excellent"
    return "good" if value <= t["good"] else "poor"


def scan(memory_dir, memo_path=None, global_memo=None, max_chars=DEFAULT_MAX_CHARS):
    entries, files, last_date = [], [], None
    if os.path.isdir(memory_dir):
        for name in sorted(os.listdir(memory_dir)):
            path = os.path.join(memory_dir, name)
            if not os.path.isfile(path) or not name.endswith(".md"):
                continue
            files.append(name)
            fm = DATE_FILE_RE.match(name)
            if fm:
                d = fm.group(1)
                last_date = d if (last_date is None or d > last_date) else last_date
            with open(path, "r", encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    m = ENTRY_RE.match(line)
                    if m and m.group(1).strip():
                        raw = m.group(1).strip()
                        entries.append({
                            "file": name, "line": i, "raw": raw,
                            "has_date": bool(re.search(r"\[\d{4}-\d{2}-\d{2}\]", raw)),
                            "has_tag": bool(TAG_RE.search(raw)),
                        })

    dup = 0
    seen = {}
    for e in entries:
        k = _norm(e["raw"])
        if not k:
            continue
        if k in seen:
            dup += 1
        else:
            seen[k] = e

    memo_chars = 0
    if memo_path and os.path.isfile(memo_path):
        with open(memo_path, "r", encoding="utf-8") as fh:
            memo_chars = len(fh.read())
    global_chars = 0
    if global_memo and os.path.isfile(global_memo):
        with open(global_memo, "r", encoding="utf-8") as fh:
            global_chars = len(fh.read())

    return {
        "memory_dir": memory_dir,
        "files": files,
        "entries": entries,
        "dup": dup,
        "memo_path": memo_path if memo_path and os.path.isfile(memo_path) else None,
        "memo_chars": memo_chars,
        "global_memo": global_memo if global_memo and os.path.isfile(global_memo) else None,
        "global_chars": global_chars,
        "last_date": last_date,
        "max_chars": max_chars,
    }


def evaluate(data, today=None):
    today = today or date.today()
    total = len(data["entries"])
    issues, fixes = [], []

    # 1 新鲜度
    if data["last_date"]:
        days = (today - datetime.strptime(data["last_date"], "%Y-%m-%d").date()).days
    else:
        days = 999
    lv_fresh = _level("freshness_days", days)

    # 2 重复率
    dup_rate = (data["dup"] / total) if total else 0.0
    lv_dup = _level("dup_rate", dup_rate)

    # 3 长期备忘占用
    usage = (data["memo_chars"] / data["max_chars"]) if data["max_chars"] else 0.0
    lv_memo = _level("memo_usage", usage)

    # 4 无日期条目率
    undated = sum(1 for e in data["entries"] if not e["has_date"])
    undated_rate = (undated / total) if total else 0.0
    lv_undated = _level("undated_rate", undated_rate)

    # 5 标签覆盖率
    tagged = sum(1 for e in data["entries"] if e["has_tag"])
    tag_rate = (tagged / total) if total else 0.0
    lv_tag = _level("tag_rate", tag_rate)

    # 6 体量（空库必须单独判定）
    # 修：空库时"重复率 0% / 占用率 0% / 无日期率 0%"三个比率指标会被判为优秀，
    # 白送 300 分，导致 0 条记忆也能拿 72 分 B 级——首轮跟用户说"你 72 分"等于误导。
    empty = (total == 0)
    if empty:
        issues.append("记忆库为空（0 条记忆）——建议先做首次建档")
        fixes.append("运行建档：把「你主要做什么 / 希望长期记住什么 / 什么不要记」写入今日日志")

    if lv_fresh == "poor":
        msg = f"记忆已 {days} 天未更新" if days < 999 else "没有任何带日期的日志"
        issues.append(msg)
        fixes.append("把最近一次结论写入今日日志（YYYY-MM-DD.md），恢复记忆新鲜度")
    if lv_dup == "poor":
        issues.append(f"重复率 {dup_rate:.0%}（>20%）：{data['dup']} 条重复")
        fixes.append("合并同义条目并保留最新日期，然后运行 check_memory.py 复核")
    if lv_memo == "poor":
        issues.append(f"长期备忘占用 {usage:.0%}（{data['memo_chars']}/{data['max_chars']} 字符），已超限")
        fixes.append("按主题合并压缩长期备忘，核对条目数守恒后重写")
    if lv_undated == "poor":
        issues.append(f"无日期条目 {undated_rate:.0%}：回忆时无法给出处")
        fixes.append("为无日期条目补 [YYYY-MM-DD] 标记")
    if lv_tag == "poor" and total:
        issues.append(f"标签覆盖率仅 {tag_rate:.0%}：不利于按主题检索")
        fixes.append("为条目补 #标签（如 #偏好 #约定 #踩坑）")

    if empty:
        score, grade = 0.0, "D (未建档)"
    else:
        levels = [lv_fresh, lv_dup, lv_memo, lv_undated, lv_tag]
        score = round(sum({"excellent": 100, "good": 70, "poor": 30}[x] for x in levels) / len(levels), 1)
        grade = "A (优秀)" if score >= 85 else "B (良好)" if score >= 70 else "C (需改进)" if score >= 50 else "D (需紧急处理)"

    return {
        "score": score,
        "grade": grade,
        "metrics": [
            {"name": "条目数", "value": total, "level": "excellent" if total else "poor"},
            {"name": "日志文件数", "value": len(data["files"]), "level": "excellent" if data["files"] else "poor"},
            {"name": "新鲜度", "value": f"{days} 天前" if days < 999 else "无记录", "level": lv_fresh},
            # 空库时三个比率指标没有分母，不能显示为「✅ 0%」——那会让首屏自相矛盾
            ({"name": "重复率", "value": "—", "level": "na"} if empty
             else {"name": "重复率", "value": f"{dup_rate:.1%}", "level": lv_dup}),
            {"name": "长期备忘占用", "value": f"{usage:.0%}（{data['memo_chars']}/{data['max_chars']}）", "level": lv_memo},
            ({"name": "无日期条目率", "value": "—", "level": "na"} if empty
             else {"name": "无日期条目率", "value": f"{undated_rate:.1%}", "level": lv_undated}),
            ({"name": "标签覆盖率", "value": "—", "level": "na"} if empty
             else {"name": "标签覆盖率", "value": f"{tag_rate:.0%}", "level": lv_tag}),
        ],
        "issues": issues,
        "fixes": fixes,
        "memory_dir": data["memory_dir"],
        "checked_at": datetime.now().isoformat(timespec="seconds"),
    }


def print_report(rep):
    print("=" * 62)
    print("【记忆系统健康度体检报告】")
    print("=" * 62)
    print(f"\n扫描位置：{rep['memory_dir']}")
    if rep.get("not_initialized"):
        print("状态：未建档（尚无记忆目录，本次按 0 条计算）")
    print(f"综合得分：{rep['score']}/100 — 等级：{rep['grade']}\n")
    print("指标：")
    for m in rep["metrics"]:
        icon = {"excellent": "✅", "good": "⚠️", "poor": "❌", "na": "·"}.get(m["level"], "·")
        print(f"  {icon} {m['name']}: {m['value']}")
    if rep["issues"]:
        print(f"\n发现的问题（{len(rep['issues'])}）：")
        for i in rep["issues"]:
            print(f"  · {i}")
    if rep["fixes"]:
        print(f"\n整改清单（{len(rep['fixes'])}）：")
        for i, f in enumerate(rep["fixes"], 1):
            print(f"  {i}. {f}")
    if not rep["issues"]:
        print("\n✅ 记忆系统运行健康")


def resolve_paths(args):
    root = args.root or os.getcwd()
    memory_dir = args.memory_dir or os.path.join(root, ".workbuddy", "memory")
    memo = args.memo or os.path.join(memory_dir, "MEMORY.md")
    global_memo = args.global_memo or os.path.join(os.path.expanduser("~"), ".workbuddy", "MEMORY.md")
    return memory_dir, memo, global_memo


def run_demo():
    demo = {
        "memory_dir": "/demo/.workbuddy/memory",
        "files": [f"2026-09-{d:02d}.md" for d in range(1, 21)],
        "entries": [{"file": "2026-09-20.md", "line": i, "raw": f"[2026-09-20] 条目 {i} ｜ #偏好",
                     "has_date": True, "has_tag": True} for i in range(1, 61)]
        + [{"file": "2026-09-10.md", "line": 9, "raw": "[2026-09-10] 老板偏好先给结论 ｜ #偏好",
            "has_date": True, "has_tag": True}] * 4,
        "dup": 3,
        "memo_path": "/demo/.workbuddy/memory/MEMORY.md",
        "memo_chars": 1650,
        "global_memo": os.path.expanduser("~/.workbuddy/MEMORY.md"),
        "global_chars": 3900,
        "last_date": (date.today().isoformat()),
        "max_chars": DEFAULT_MAX_CHARS,
    }
    print_report(evaluate(demo))


def selftest():
    today = date(2026, 10, 1)

    def build(memory_dir, memo_path, entries, last_date, memo_chars):
        return {
            "memory_dir": memory_dir, "files": [], "entries": entries, "dup": 0,
            "memo_path": memo_path, "memo_chars": memo_chars, "global_memo": None,
            "global_chars": 0, "last_date": last_date, "max_chars": DEFAULT_MAX_CHARS,
        }

    good_entries = [
        {"file": "2026-09-30.md", "line": i, "raw": f"[2026-09-30] 条目 {i} ｜ #约定",
         "has_date": True, "has_tag": True}
        for i in range(1, 21)
    ]
    good = evaluate(build("/t/good", "/t/good/MEMORY.md", good_entries, "2026-09-30", 1200), today)
    assert good["score"] >= 85, f"健康样例应得 A，实际 {good['grade']} {good['score']}"
    assert good["issues"] == [], f"健康样例不应有问题，实际 {good['issues']}"

    bad_entries = [
        {"file": "2026-06-01.md", "line": i, "raw": f"条目 {i} 没有日期也没有标签",
         "has_date": False, "has_tag": False}
        for i in range(1, 21)
    ]
    bad = evaluate(build("/t/bad", "/t/bad/MEMORY.md", bad_entries, "2026-06-01", 3600), today)
    assert bad["score"] < 50, f"问题样例应为 D，实际 {bad['grade']} {bad['score']}"
    assert len(bad["issues"]) >= 4, f"问题样例应至少 4 类问题，实际 {bad['issues']}"

    empty = evaluate(build("/t/empty", None, [], None, 0), today)
    assert any("记忆库为空" in i for i in empty["issues"]), "空目录应提示建档"
    assert empty["score"] <= 20, f"空目录不得因比率指标全 0 而虚高，实际 {empty['score']} {empty['grade']}"
    assert "未建档" in empty["grade"], f"空目录等级应标注未建档，实际 {empty['grade']}"
    ratio_levels = {m["name"]: m["level"] for m in empty["metrics"]
                    if m["name"] in ("重复率", "无日期条目率", "标签覆盖率")}
    assert ratio_levels and all(v == "na" for v in ratio_levels.values()), \
        f"空库的比率指标没有分母，不得显示为优秀，实际 {ratio_levels}"

    # 回归：真实新用户的工作区里压根没有 .workbuddy/memory 目录。
    # 旧版在这里直接打印「❌ 未找到记忆目录」并 return 2，而首轮入口协议第一步就是体检——
    # 等于 100% 的新用户开局先吃一个错误。目录不存在属「未建档」，不是错误。
    with tempfile.TemporaryDirectory() as td:
        fresh_root = os.path.join(td, "fresh-workspace")
        os.makedirs(fresh_root)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--root", fresh_root])
        out = buf.getvalue()
        assert code == 0, f"未建档工作区应正常退出（0），实际 {code}"
        assert "未建档" in out, "未建档工作区应明确标注「未建档」"
        assert "❌ 未找到记忆目录" not in out, "首轮体检不得对未建档用户报错"
        assert "0/100" in out, "未建档工作区应按 0 分展示"
        assert "✅ 重复率" not in out, "空库不得把「0% 重复」显示成优秀（首屏会自相矛盾）"
        # 只读：体检不得替用户建目录、写文件
        assert not os.path.exists(os.path.join(fresh_root, ".workbuddy")), "体检不得创建记忆目录"

    print("✅ 自测通过：健康样例 A 级 0 问题；问题样例 D 级 "
          f"{len(bad['issues'])} 类问题；空目录 0 分且标注未建档；未建档工作区（目录不存在）正常出报告")
    print(f"   健康样例 {good['score']} 分 / 问题样例 {bad['score']} 分 / 空库 {empty['score']} 分")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="记忆健康度体检")
    ap.add_argument("--root", help="工作区目录（自动探测 .workbuddy/memory）")
    ap.add_argument("--memory-dir", help="记忆目录")
    ap.add_argument("--memo", help="项目长期备忘文件")
    ap.add_argument("--global-memo", help="跨项目长期备忘文件")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="评分 <70 时以退出码 1 结束")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.demo:
        run_demo()
        return 0

    memory_dir, memo, global_memo = resolve_paths(args)
    # 路径存在但不是目录（如误传成文件）→ 输入错误；目录不存在 → 未建档，正常出报告。
    # 首轮入口协议的第一步就是体检，对未建档用户报错等于把新用户挡在门外。
    if os.path.exists(memory_dir) and not os.path.isdir(memory_dir):
        print(f"❌ 记忆路径不是目录：{memory_dir}")
        print("   请检查 --memory-dir / --root 是否指到了文件")
        return 2
    not_initialized = not os.path.isdir(memory_dir)

    data = scan(memory_dir, memo, global_memo, args.max_chars)
    rep = evaluate(data)
    rep["not_initialized"] = not_initialized
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print_report(rep)

    if args.strict and rep["score"] < 70:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
