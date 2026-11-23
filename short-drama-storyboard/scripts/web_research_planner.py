#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增强联网调研计划（报告型，返回 0）：六波次关键词矩阵 + 信源清单 + 落笔口径。

用途：月度进化与重大升级前执行，保证每条联网结论可溯源（来源 + 日期 + 口径）。
用法：
  python web_research_planner.py --out 调研计划.md
  python web_research_planner.py --wave 3
  python web_research_planner.py --self-test
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

WAVES = [
    ("W1 政策与合规", [
        "微短剧 管理办法 最新 施行 修订",
        "微短剧 备案 分类 一类 二类 三类 发行许可",
        "AI 生成 微短剧 标识 要求 每集",
        "微短剧 内容红线 禁止 11 项",
    ]),
    ("W2 平台规格与激励", [
        "抖音 短剧 版权中心 单集时长 新规",
        "红果短剧 激励 政策 总时长 门槛",
        "抖音原生 短剧 激励 分成 品类",
        "快手 短剧 规格 竖屏 时长",
    ]),
    ("W3 分镜工艺与行业基准", [
        "短剧 分镜 表 字段 规范 镜号",
        "竖屏短剧 构图 安全区 字幕 字号",
        "短剧 镜头数 平均镜长 节奏",
        "短剧 拍摄 周期 成本 效率",
    ]),
    ("W4 AI 生成能力", [
        "AI 视频模型 单次时长 2026 对比",
        "即梦 Seedance 参考图 角色一致性",
        "可灵 Kling 首尾帧 动态化 时长",
        "AI 短剧 废片率 成本 一次通过率",
    ]),
    ("W5 竞品与爆款", [
        "短剧 爆款 分镜 拆解 案例",
        "短剧 完播率 钩子 前3秒 设计",
        "短剧 投流 素材 封面 文案",
        "短剧 出海 本地化 分镜",
    ]),
    ("W6 复核与交叉验证", [
        "上轮结论 复核 是否调整",
        "平台 官方公告 当期 口径",
        "行业 数据 更新 规模 用户",
        "政策 解释 官方 问答",
    ]),
]
SOURCES = [
    "国家广播电视总局官网与公开文件（政策第一信源）",
    "平台官方公告与创作者中心（规格第一信源）",
    "平台官方激励活动页（分成与门槛）",
    "行业垂直媒体与数据机构（交叉验证，需标注口径）",
    "模型厂商官方文档（单次时长、定价、能力）",
]
WRITE_RULE = [
    "每条结论按「来源 + 日期 + 口径」三要素落笔",
    "无法联网时显式标注「基于本期资源库，未联网校验」",
    "平台参数以当期公告为准，历史数据只作趋势参考",
    "冲突时以官方信源为准，并在交付中标注争议点",
    "更新后必须重跑 library_index --verify 与 monthly_evolution --check",
]


def render(wave=None):
    L = ["# 增强联网调研计划（六波次）", "",
         "> 触发时机：月度进化（每月 1 号 00:00–01:00）与重大版本升级前。",
         "> 时效锚点：%s ｜ 技能：short-drama-storyboard"
         % hslib.CALIBER.get("anchor", "2026-09"), ""]
    L.append("## 一、关键词矩阵")
    L.append("")
    L.append("| 波次 | 关键词 | 状态 |")
    L.append("| --- | --- | --- |")
    for name, kws in WAVES:
        if wave and not name.startswith("W%d" % wave):
            continue
        for i, k in enumerate(kws):
            L.append("| %s | %s | □ |" % (name if i == 0 else "", k))
    L.append("")
    L.append("## 二、信源清单（优先级从高到低）")
    L.append("")
    for i, s in enumerate(SOURCES, 1):
        L.append("%d. %s" % (i, s))
    L.append("")
    L.append("## 三、落笔口径")
    L.append("")
    for r in WRITE_RULE:
        L.append("- " + r)
    L.append("")
    L.append("## 四、本期核验结论（2026-09-19 实测，供对照）")
    L.append("")
    L.append("| 结论 | 来源 | 日期 |")
    L.append("| --- | --- | --- |")
    for c, s, d in [
        ("《微短剧发展管理办法》2026-09-01 施行，分三类备案，11 条红线",
         "国家广播电视总局", "2026-09"),
        ("AI 生成微短剧须在每集明显位置添加提示标识", "《微短剧发展管理办法》", "2026-09"),
        ("真人剧单集时长须 ≤3 分钟，建议 1 分 30 秒左右",
         "抖音集团短剧版权中心", "2026-06-05 起"),
        ("红果激励：竖屏、总物理时长 ≥100 分钟；抖音原生 ≥70 分钟",
         "短剧版权中心品类激励", "2026-08-16 生效"),
        ("即梦 Seedance 2.5 单次 30s、最多 50 参考输入；可灵 Kling 3.0 单次 3–15s",
         "厂商公开资料与实测", "2026-09"),
        ("OpenAI 已于 2026-03 关停 Sora 视频生成应用及 API", "公开报道", "2026-03"),
    ]:
        L.append("| %s | %s | %s |" % (c, s, d))
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--wave", type=int)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    md = render(a.wave)
    if a.out:
        p = os.path.abspath(a.out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8", newline="\n").write(md)
        print("  调研计划已输出：%s" % p)
    else:
        print(md)
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    md = render()
    chk("六波次齐全", all(("W%d" % i) in md for i in range(1, 7)))
    chk("关键词 ≥24 条", md.count("| □ |") >= 24)
    chk("含信源清单", "信源清单" in md and len(SOURCES) >= 5)
    chk("含落笔口径", "来源 + 日期 + 口径" in md)
    chk("含本期核验结论表", "本期核验结论" in md and "2026-09-01" in md)
    w3 = render(3)
    chk("按波次过滤生效", "W3" in w3 and "W1" not in w3)
    print("web_research_planner self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
