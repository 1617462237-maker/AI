#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""月度进化审计（门禁型：--check 返回 0 已同步 / 1 需进化）。

每月 1 号 00:00–01:00 执行：审计 → 联网核验 → 更新锚点 → 追加 changelog → 复验。
记录型文件（changelog）显式排除，永不判为滞后。

用法：
  python monthly_evolution.py --check
  python monthly_evolution.py --report
  python monthly_evolution.py --self-test
"""
import argparse
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib
import library_index as LI

# 时效分级：T1 高波动（每月）/ T2 中波动（每季）/ T3 低波动（每半年）
LEVELS = {
    "T1": ["07-vertical-drama-special-rules.md", "15-platform-adaptation-matrix.md",
           "18-compliance-and-ai-labeling.md"],
    "T2": ["06-duration-estimation-model.md", "14-beat-and-emotion-alignment.md",
           "16-shotlist-128-dimension-gate.md"],
}
LEVEL_LIMIT = {"T1": 1, "T2": 3, "T3": 6}


def level_of(f):
    for k, v in LEVELS.items():
        if f in v:
            return k
    return "T3"


def check(now=None):
    t = datetime.date.today() if now is None else None
    now = now or (t.year, t.month)
    items = LI.scan()
    tasks, ok_list = [], []
    for it in items:
        if it["record"]:
            continue
        lv = level_of(it["file"])
        lag = LI.lag_months(it["anchor"], now)
        limit = LEVEL_LIMIT[lv]
        if lag is None or lag > limit:
            tasks.append({"file": it["file"], "level": lv, "anchor": it["anchor"],
                          "lag": lag, "limit": limit})
        else:
            ok_list.append(it["file"])
    return {"now": now, "tasks": tasks, "ok": ok_list, "total": len(items)}


def report(now=None):
    r = check(now)
    L = ["# 月度进化审计报告", "",
         "> 审计时点：%04d-%02d ｜ 知识件 %d 件" % (r["now"][0], r["now"][1], r["total"]),
         ""]
    L.append("## 一、结论")
    L.append("")
    if r["tasks"]:
        L.append("**需进化**：%d 件指标滞后。" % len(r["tasks"]))
    else:
        L.append("**时效已同步**：无滞后指标。")
    L.append("")
    L.append("## 二、进化任务清单")
    L.append("")
    if r["tasks"]:
        L.append("| 文件 | 级别 | 当前锚点 | 滞后月数 | 阈值 | 动作 |")
        L.append("| --- | --- | --- | --- | --- | --- |")
        for t in r["tasks"]:
            L.append("| %s | %s | %s | %s | %d | 联网核验并更新锚点 + 追加 changelog |"
                     % (t["file"], t["level"], t["anchor"] or "—", t["lag"], t["limit"]))
    else:
        L.append("无")
    L.append("")
    L.append("## 三、复验步骤")
    L.append("")
    L.append("1. 重跑 `python scripts/monthly_evolution.py --check` 确认「时效已同步」")
    L.append("2. 重跑 `python scripts/library_index.py --verify`")
    L.append("3. 重跑 `python scripts/self_test.py` 与 `python scripts/e2e_acceptance.py`")
    L.append("4. bump version 并重新打包上传（平台重传必须递增版本）")
    L.append("")
    L.append("## 四、输出侧要求")
    L.append("")
    L.append("- 联网结论按「来源 + 日期 + 口径」三要素落笔")
    L.append("- 无法联网时显式标注「基于当期资源库，未联网校验」")
    L.append("- 生成内容含中文时，所有解析一律走显式字段标记，不做自然语言推断")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--now", help="模拟时点 YYYY-MM")
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    now = None
    if a.now:
        y, m = a.now.split("-")
        now = (int(y), int(m))
    if a.report or a.out:
        md = report(now)
        if a.out:
            p = os.path.abspath(a.out)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(md)
            print("  报告已输出：%s" % p)
        else:
            print(md)
        return 0
    r = check(now)
    print("月度进化审计（%04d-%02d）" % r["now"])
    print("  知识件 %d 件 ｜ 已同步 %d 件 ｜ 需进化 %d 件"
          % (r["total"], len(r["ok"]), len(r["tasks"])))
    for t in r["tasks"]:
        print("  [TASK ] %-44s %s 级 锚点 %s 滞后 %s 月（阈值 %d）"
              % (t["file"], t["level"], t["anchor"], t["lag"], t["limit"]))
    print("  结论：%s" % ("时效已同步" if not r["tasks"] else "需进化"))
    return 0 if not r["tasks"] else 1


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    r = check(now=(2026, 9))
    chk("当月检查无任务", not r["tasks"])
    chk("已同步件数 = 知识件总数 - 记录型",
        len(r["ok"]) == r["total"] - 1)

    r2 = check(now=(2027, 6))
    chk("9 个月后全部超阈值", len(r2["tasks"]) == r["total"] - 1)

    r3 = check(now=(2026, 11))
    t1 = [t for t in r3["tasks"] if t["level"] == "T1"]
    t3 = [t for t in r3["tasks"] if t["level"] == "T3"]
    chk("T1 阈值 1 月先触发", len(t1) > 0)
    chk("T3 阈值 6 月未触发", len(t3) == 0)

    chk("changelog 被显式排除",
        all(t["file"] != "21-changelog.md" for t in check(now=(2027, 12))["tasks"]))
    chk("level_of 分级正确", level_of("07-vertical-drama-special-rules.md") == "T1"
        and level_of("01-shotlist-spec-and-fields.md") == "T3")

    md = report(now=(2027, 3))
    chk("报告含任务清单", "进化任务清单" in md and "复验步骤" in md)
    chk("报告可读到滞后项", "联网核验并更新锚点" in md)
    print("monthly_evolution self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
