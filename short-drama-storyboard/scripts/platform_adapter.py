#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台适配：按目标平台输出改造动作清单（报告型，返回 0）。

用法：
  python platform_adapter.py --platform 红果 [--input 分镜脚本.md]
  python platform_adapter.py --list
  python platform_adapter.py --self-test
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

PLATFORMS = {
    "红果": {"frame": "9:16 1080×1920", "dur": (60, 90), "shots": (40, 70),
             "avg": (1.3, 2.0), "shot_max": 3.0,
             "acts": ["单镜上限压到 3.0s", "字幕字号 +2 级", "钩子段 2–4 镜",
                      "每 10 秒一个信息点"]},
    "抖音": {"frame": "9:16 1080×1920", "dur": (60, 120), "shots": (45, 80),
             "avg": (1.5, 2.2), "shot_max": 4.0,
             "acts": ["首镜冲突直给", "第 3 秒留钩", "卡点前 5 秒情绪峰"]},
    "快手": {"frame": "9:16 1080×1920", "dur": (60, 100), "shots": (45, 75),
             "avg": (1.5, 2.2), "shot_max": 4.0,
             "acts": ["情感镜时长 +0.5s", "增加生活细节插入镜", "光线偏自然"]},
    "番茄": {"frame": "9:16 1080×1920", "dur": (70, 120), "shots": (50, 85),
             "avg": (1.6, 2.4), "shot_max": 4.0,
             "acts": ["道具符号化", "爽点加密至每 20 秒一次"]},
    "横屏": {"frame": "16:9 1920×1080", "dur": (120, 300), "shots": (60, 110),
             "avg": (2.0, 3.5), "shot_max": 4.0,
             "acts": ["增加 FS/LS 定空间镜", "走位允许横向", "单镜上限 4.0s"]},
    "海外": {"frame": "9:16 1080×1920", "dur": (60, 90), "shots": (40, 70),
             "avg": (1.3, 2.0), "shot_max": 4.0,
             "acts": ["台词压缩 20%", "文化符号本地化", "字幕双语",
                      "减少中文特有梗"]},
}


def analyze(text, platform):
    spec = PLATFORMS[platform]
    shots = hslib.parse_shotlist(text)
    issues, acts = [], []
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "acts": spec["acts"], "stats": {}}
    total = sum(s.get("dur_v") or 0 for s in shots)
    n = len(shots)
    avg = total / n if n else 0
    if not (spec["dur"][0] <= total <= spec["dur"][1]):
        lo, hi = spec["dur"]
        issues.append("目标平台 %s 单集 %d–%ds，本片 %.1fs 不在区间" % (platform, lo, hi, total))
        acts.append("按比例缩放镜长至 %d–%ds（改镜长不改镜号）" % (lo, hi))
    if not (spec["shots"][0] <= n <= spec["shots"][1]):
        lo, hi = spec["shots"]
        issues.append("目标平台 %s 镜数 %d–%d，本片 %d 镜不在区间" % (platform, lo, hi, n))
        acts.append("扩/缩镜至 %d–%d 镜（优先拆并反应镜与插入镜）" % (lo, hi))
    if not (spec["avg"][0] <= avg <= spec["avg"][1]):
        issues.append("平均镜长 %.2fs 超出 %s 区间 %.1f–%.1fs"
                      % (avg, platform, spec["avg"][0], spec["avg"][1]))
    over = [s["no"] for s in shots if (s.get("dur_v") or 0) > spec["shot_max"]]
    if over:
        issues.append("超出 %s 单镜上限 %.1fs：%s" % (platform, spec["shot_max"], over[:5]))
        acts.append("压缩上述镜至 %.1fs 内或拆镜" % spec["shot_max"])
    if platform == "海外":
        ch = sum(hslib.count_no_punct(s.get("line", "")) for s in shots)
        if ch > 0:
            acts.append("台词总字数约 %d，按 -20%% 目标压到 %d 字内" % (ch, int(ch * 0.8)))
    if platform == "红果":
        acts.append("字幕统一放大 2 级并复检下安全区避让")
    return {"pass": not issues, "issues": issues, "acts": spec["acts"] + acts,
            "stats": {"shots": n, "total": round(total, 1), "avg": round(avg, 2),
                      "frame": spec["frame"]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--platform", default="红果")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.list:
        for k, v in PLATFORMS.items():
            print("  %-4s %-18s 单集 %d–%ds 镜数 %d–%d 平均 %.1f–%.1fs"
                  % (k, v["frame"], v["dur"][0], v["dur"][1], v["shots"][0],
                     v["shots"][1], v["avg"][0], v["avg"][1]))
        return 0
    if a.platform not in PLATFORMS:
        print("[FAIL] 未知平台 %s，可选：%s" % (a.platform, "、".join(PLATFORMS)))
        return 1
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text, a.platform)
    print("平台适配：%s（%s）" % (a.platform, r["stats"].get("frame")))
    print("  镜头 %s ｜ 合计 %.1fs ｜ 平均 %.2fs"
          % (r["stats"].get("shots"), r["stats"].get("total", 0), r["stats"].get("avg", 0)))
    for i in r["issues"]:
        print("  [ISSUE] " + i)
    for x in r["acts"]:
        print("  [ACT  ] " + x)
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    chk("平台字典 6 个", len(PLATFORMS) == 6)
    r_hg = analyze(gold, "红果")
    chk("负向：金样本（60s/30镜）不适配红果被捕获", not r_hg["pass"])
    chk("红果适配给出动作", len(r_hg["acts"]) >= 4)
    r_dy = analyze(gold, "抖音")
    chk("金样本可适配抖音（镜数 45–80 亦不足，仍报镜数）",
        any("镜数" in i for i in r_dy["issues"]))
    r_hp = analyze(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|4.0|")]), "横屏")
    chk("横屏单镜上限 4.0s 不误报超限", not any("单镜上限" in i for i in r_hp["issues"]))
    chk("空输入 FAIL", not analyze("x", "红果")["pass"])
    print("platform_adapter self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
