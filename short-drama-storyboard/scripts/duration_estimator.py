#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""时长估算（三因子模型）与总时长收敛核算（门禁型，0/1）。

三因子：基准时长(景别) × 动作系数 × 台词约束修正。
用法：
  python duration_estimator.py --input 分镜脚本.md
  python duration_estimator.py --self-test
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

BASE_DUR = {"ELS": 2.8, "LS": 2.8, "FS": 2.0, "MFS": 1.8, "MS": 1.6,
            "MCU": 1.3, "CU": 1.1, "ECU": 0.9, "INS": 0.8}
MOVE_ADD = 0.4
HEAVY = ("跑", "打", "摔", "冲", "追", "撕", "砸", "推倒", "抱", "挣脱")
MID = ("走", "起身", "开门", "蹲", "坐下", "站起", "转身", "后退", "逼近")
LIGHT = ("抬头", "转头", "递", "抬手", "低头", "视线", "点", "握", "松开", "摩挲")


def action_coef(text):
    t = text or ""
    if any(k in t for k in HEAVY):
        return 1.50, "重"
    if any(k in t for k in MID):
        return 1.25, "中"
    if any(k in t for k in LIGHT):
        return 1.10, "轻"
    return 1.00, "静态"


def line_text(line):
    """取台词实质内容（去掉角色名/类型前缀）。"""
    for sep in ("：", ":"):
        if sep in line:
            return line.split(sep)[-1]
    return line


def analyze(text):
    shots = hslib.parse_shotlist(text)
    issues, warns = [], []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}}

    speed = hslib.CALIBER["speed"]
    slack = hslib.CALIBER["line_slack"]
    est_rows, n_line_over = [], 0

    for s in shots:
        no, code = s.get("no", ""), (s.get("size", "") or "").strip().upper()
        dur = s.get("dur_v")
        if dur is None:
            issues.append("%s 时长缺失或不可解析：%r" % (no, s.get("dur", "")))
            continue
        if dur < hslib.CALIBER["shot_min"]:
            issues.append("%s 时长 %.1fs 低于下限 %.1fs" % (no, dur, hslib.CALIBER["shot_min"]))
        if dur > hslib.CALIBER["shot_max"]:
            issues.append("%s 时长 %.1fs 超过上限 %.1fs" % (no, dur, hslib.CALIBER["shot_max"]))

        coef, act = action_coef(s.get("action", ""))
        mv = (s.get("move", "") or "").strip()
        base = BASE_DUR.get(code, 1.5) + (MOVE_ADD if (mv and not mv.startswith("固定")) else 0)
        est = round(base * coef, 1)

        ln = (s.get("line", "") or "").strip()
        if ln and ln not in ("—", "-", "无"):
            n = hslib.count_no_punct(line_text(ln))
            need = n / speed
            if need > dur * slack:
                n_line_over += 1
                issues.append("%s 台词超时：%d 字需 %.1fs，本镜仅 %.1fs（上限 %.1fs）"
                              % (no, n, need, dur, dur * slack))
        est_rows.append((no, dur, est, act))

    total = sum(r[1] for r in est_rows)
    declared = None
    m = re.search(r"目标时长[:：]\s*([0-9.]+)\s*s", text)
    if m:
        declared = float(m.group(1))
    if declared:
        lo, hi = declared * (1 - hslib.CALIBER["total_tol"]), declared * (1 + hslib.CALIBER["total_tol"])
        if not (lo <= total <= hi):
            issues.append("全集合计 %.1fs 与目标 %.1fs 偏差 %.1f%%（容差 ±%.0f%%）"
                          % (total, declared, abs(total - declared) / declared * 100,
                             hslib.CALIBER["total_tol"] * 100))
    else:
        warns.append("未声明目标时长，跳过全集合计收敛核算")

    for sc, ss in hslib.group_by_scene(shots):
        sub = sum(x.get("dur_v") or 0 for x in ss)
        d = None
        for line in hslib.iter_lines(text):
            if line.startswith("|"):
                cells = hslib.split_row(line)
                if len(cells) >= 5 and cells[0] == sc:
                    mm = re.search(r"([0-9.]+)\s*s", cells[4])
                    if mm:
                        d = float(mm.group(1))
        if d:
            if abs(sub - d) / d > hslib.CALIBER["scene_tol"]:
                issues.append("%s 合计 %.1fs 与预估 %.1fs 偏差 %.1f%%（容差 ±%.0f%%）"
                              % (sc, sub, d, abs(sub - d) / d * 100,
                                 hslib.CALIBER["scene_tol"] * 100))

    n = len(est_rows)
    avg = total / n if n else 0
    if not (hslib.CALIBER["avg_min"] <= avg <= hslib.CALIBER["avg_max"]):
        issues.append("平均镜长 %.2fs 不在 %.1f–%.1fs 区间"
                      % (avg, hslib.CALIBER["avg_min"], hslib.CALIBER["avg_max"]))

    hook = sum(r[1] for r in est_rows[:hslib.CALIBER["hook_shots"]])
    if hook > hslib.CALIBER["hook_max"]:
        issues.append("钩子段（前 %d 镜）合计 %.1fs 超过上限 %.1fs"
                      % (hslib.CALIBER["hook_shots"], hook, hslib.CALIBER["hook_max"]))

    rise = 0
    for i in range(1, n):
        if abs(est_rows[i][1] - est_rows[i - 1][1]) < 0.2:
            rise += 1
        else:
            rise = 0
        if rise >= 4:
            warns.append("%s 起连续 ≥5 镜镜长几乎相同（节奏平板）" % est_rows[i - 4][0])
            rise = 0
            break

    return {"pass": not issues, "issues": issues, "warns": warns,
            "stats": {"total": round(total, 1), "declared": declared,
                      "avg": round(avg, 2), "shots": n, "hook": round(hook, 1),
                      "line_over": n_line_over, "estimate": est_rows}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--table", action="store_true", help="打印逐镜建议时长")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    st = r["stats"]
    print("时长估算与收敛核算")
    print("  镜头 %s ｜ 全集合计 %.1fs ｜ 目标 %s ｜ 平均镜长 %.2fs ｜ 钩子段 %.1fs"
          % (st.get("shots"), st.get("total", 0), st.get("declared"), st.get("avg", 0),
             st.get("hook", 0)))
    if a.table:
        print("  镜号            实填   建议   动作")
        for no, dur, est, act in st.get("estimate", []):
            print("  %-14s %5.1f  %5.1f  %s" % (no, dur, est, act))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for w in r["warns"]:
        print("  [WARN ] " + w)
    print("  结论：%s" % ("PASS" if r["pass"] else "FAIL"))
    return 0 if r["pass"] else 1


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    r = analyze(gold)
    chk("金样本 PASS", r["pass"])
    chk("金样本合计 60.0s", abs(r["stats"]["total"] - 60.0) < 0.05)
    chk("金样本平均镜长 2.0s", abs(r["stats"]["avg"] - 2.0) < 0.01)
    chk("金样本台词零超时", r["stats"]["line_over"] == 0)
    chk("钩子段 3.4s ≤ 3.5s", r["stats"]["hook"] <= hslib.CALIBER["hook_max"])

    n1 = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|5.2|")]))
    chk("负向：单镜超上限被拦截", any("超过上限" in i for i in n1["issues"]))

    n2 = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|0.3|")]))
    chk("负向：单镜低于下限被拦截", any("低于下限" in i for i in n2["issues"]))

    n3 = analyze(hslib.golden_variant([("SC01", 8, "|我不同意。|", "|我不同意，这件事我不会再退让一步。|")]))
    chk("负向：台词超时被拦截", any("台词超时" in i for i in n3["issues"]))

    n4 = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|2.8|")]))
    chk("负向：全集合计偏差被拦截", any("全集合计" in i for i in n4["issues"]))

    n5 = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|3.4|")]))
    chk("负向：单场合计偏差被拦截", any("合计" in i and "预估" in i for i in n5["issues"]))

    chk("空文本 FAIL", not analyze("x")["pass"])
    print("duration_estimator self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
