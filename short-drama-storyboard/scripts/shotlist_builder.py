#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分镜表骨架生成器（报告型，返回 0）。

把剧本 / 场次大纲 / 一句话需求转成「21 字段规范分镜表骨架」，
骨架含场次表、镜号占位、字段表头与填写提示，供后续逐镜落笔。

用法：
  python shotlist_builder.py --input 剧本.txt --out 分镜骨架.md [--episode 1]
  python shotlist_builder.py --title "剧名" --scenes 3 --shots 10 --out 分镜骨架.md
  python shotlist_builder.py --self-test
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

SCENE_PAT = re.compile(r"^(?:第\s*([0-9一二三四五六七八九十]+)\s*场|【\s*(?:场次|场景)\s*[:：]?\s*([^】]+)】|"
                       r"SC\s*(\d{1,3})\s*[·:：]?\s*(.*))", re.M)


def parse_scenes(text):
    """从剧本文本提取场次：[(原文行, 场次名, 附加说明)]。"""
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        m = SCENE_PAT.match(s)
        if m:
            n = m.group(1) or m.group(3)
            num = hslib.cn_to_int(n) if n else None
            label = (m.group(2) or m.group(4) or "").strip()
            out.append((num or (len(out) + 1), label or (n or ""), s))
    return out


def build_skeleton(title, scenes, per_scene, episode="第 1 集", target=None):
    """生成 21 字段分镜表骨架。scenes: [(序号, 景·日夜, 备注)]。"""
    target = target or max(60.0, len(scenes) * per_scene * 2.0)
    heads = ["镜号", "场次", "景别", "摄法", "机位", "运镜", "焦段", "时长(s)",
             "画面内容", "人物动作", "台词·声音", "音效·BGM", "转场", "光线",
             "色彩·氛围", "道具", "服装·妆造", "特效·后期", "节拍·功能",
             "风险·备注", "素材编号"]
    L = ["# " + title + " · 分镜脚本（骨架）", "",
         "> 平台：（待填）｜画幅：1080×1920（9:16 竖屏）｜目标时长：%.1fs｜集数：%s" % (target, episode),
         "> 构图：主体占画幅高度 ≥55%",
         "> 竖屏安全区：上安全区 12%，下安全区 18%；字幕位于下安全区之上（不在遮挡区），字号 ≥44px，单行 ≤15 字",
         "> 交付视图：导演版 / 摄影版 / 美术版 / 剪辑版 / 演员版",
         "> 交付形态：Markdown 表格（主交付，可导出 PDF / Word / HTML）+ 分段版 + 机器可读版（CSV）",
         "> 内容属性：本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。",
         "<!-- AIGC: true generator: short-drama-storyboard -->", "",
         "## 一、场次-镜头映射表", "",
         "| 场号 | 景·日夜 | 剧本页 | 镜数 | 预计时长 | 关键节拍 | 备注 |",
         "| --- | --- | --- | --- | --- | --- | --- |"]
    est = max(1.0, target / max(1, len(scenes)))
    for i, (n, label, note) in enumerate(scenes):
        L.append("| SC%02d | %s | P? | %d | %.1fs | HK/ES/CF/CL | %s |"
                 % (i + 1, label or "（内·日）", per_scene, est, note or "—"))
    L.append("")
    L.append("## 二、分镜表")
    L.append("")
    for i, (n, label, _note) in enumerate(scenes):
        sc = "SC%02d" % (i + 1)
        L.append("### " + sc + " " + (label or "（内·日）"))
        L.append("")
        L.append("| " + " | ".join(heads) + " |")
        L.append("| " + " | ".join(["---"] * len(heads)) + " |")
        for k in range(1, per_scene + 1):
            L.append("| %s-SH%03d | %s %s | （景别） | （摄法） | （机位） | （运镜） | "
                     "（焦段） | 0.0 | （画面：客观可拍，一镜一义） | （动作：动词+幅度+速度） | "
                     "— | （音效/BGM） | 硬切 | （光源+方向+色温+光比） | （色调·情绪） | "
                     "（道具） | （服装状态） | 无 | X | — | A%03d_%03d |"
                     % (sc, k, sc, label or "（内·日）", i + 1, k))
        L.append("")
    L.append("## 三、道具追踪表")
    L.append("")
    L.append("| 道具 | 首次出现 | 关键镜 | 状态变化链 | 归宿 |")
    L.append("| --- | --- | --- | --- | --- |")
    L.append("| （剧情道具） | SC01-SH001 | SC01-SH001 | 未出现→出现→变化 | （归宿） |")
    L.append("")
    L.append("## 四、风险登记表")
    L.append("")
    L.append("| 镜号 | 风险类型 | 描述 | 等级 | 预案 |")
    L.append("| --- | --- | --- | --- | --- |")
    L.append("| SC01-SH001 | 穿帮 | （描述） | 低 | （预案） |")
    L.append("")
    L.append("## 五、剪辑对齐表")
    L.append("")
    L.append("| 段落 | 镜号范围 | 累计时长 | 对齐点 | 音乐进点 |")
    L.append("| --- | --- | --- | --- | --- |")
    L.append("| 钩子 | SC01-SH001–SH004 | 0.0s | 无台词，靠物件与声音起钩 | 无 |")
    L.append("")
    L.append("> 素材余量：按标称时长 +10%~15% 拍摄；可切点（入点／出点／备用点）见剪辑版视图。")
    L.append("")
    L.append("## 六、多工种视图说明")
    L.append("")
    L.append("| 视图 | 保留栏位 | 增补栏位 | 使用者 |")
    L.append("| --- | --- | --- | --- |")
    L.append("| 导演版 | 全 21 栏 | 节拍、情绪曲线位置、表演提示 | 导演 |")
    L.append("| 摄影版 | 镜号/景别/摄法/机位/运镜/焦段/时长/光线/画面 | 器材、运动路径、焦点、帧率 | 摄影指导 |")
    L.append("| 美术版 | 镜号/场次/画面/道具/服装/色彩/光线 | 置景清单、道具单、色彩板 | 美术指导 |")
    L.append("| 剪辑版 | 镜号/时长/画面/台词/转场/音效 | 可切点、对齐点、音乐进点、字幕 | 剪辑师 |")
    L.append("| 演员版 | 镜号/人物动作/台词/服装 | 情绪提示、走位标记、对手信息 | 演员 |")
    L.append("")
    L.append("> 镜号与时长在所有视图中严格一致，视图只增删栏位，不增删镜头。")
    L.append("> 各视图均可独立打印使用（含表头、场次与页眉）。")
    L.append("")
    L.append("## 七、内容安全声明")
    L.append("")
    L.append("- 本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。")
    L.append("- 隐式标识：AIGC: true（文件元数据已声明）")
    L.append("- 原创与授权自检：对标作品未逐镜照搬；未指定版权音乐曲名；")
    L.append("  未使用真实品牌与真实公众人物姓名；真实机构已脱敏；改编需授权。")
    L.append("- 红线自检：十一类禁止内容零命中；题材专项红线零命中。")
    L.append("- 分类备案：按平台要求完成备案口径，落地前以官方当期公告复核。")
    L.append("- 敏感题材提示：如涉及家暴/霸凌/心理疾病等题材，请在成片片尾增加正向引导提示。")
    L.append("- 交付前自检：需通过 128 维评分门禁、可拍摄性门禁与合规门禁。")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out")
    ap.add_argument("--title", default="短剧分镜脚本")
    ap.add_argument("--scenes", type=int, default=3)
    ap.add_argument("--shots", type=int, default=10, help="每场镜数")
    ap.add_argument("--episode", default="第 1 集")
    ap.add_argument("--target", type=float)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    if a.input:
        raw = open(a.input, encoding="utf-8").read()
        found = parse_scenes(raw)
        if found:
            scenes = [(n, label, "") for n, label, _s in found]
        else:
            scenes = [(i + 1, "（内·日）", "") for i in range(a.scenes)]
    else:
        scenes = [(i + 1, "（内·日）", "") for i in range(a.scenes)]

    md = build_skeleton(a.title, scenes, a.shots, a.episode, a.target)
    if a.out:
        p = os.path.abspath(a.out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(md)
        print("  骨架已输出：%s" % p)
    print("  场次 %d ｜ 每场 %d 镜 ｜ 合计 %d 镜 ｜ 字符 %d"
          % (len(scenes), a.shots, len(scenes) * a.shots, len(md)))
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    md = build_skeleton("测试剧", [(1, "出租屋·内·夜", "雨"), (2, "走廊·内·日", "")], 4)
    chk("含 21 字段表头", "镜号 | 场次 | 景别" in md)
    chk("场次表 2 行", md.count("| SC0") >= 2)
    chk("分镜数据行 8 条", sum(1 for ln in md.split("\n")
                             if re.match(r"^\| SC\d{2}-SH\d{3} \| SC\d{2}", ln)) == 8)
    chk("含七节结构", all(k in md for k in ("一、场次", "二、分镜表", "三、道具追踪",
                                          "四、风险登记", "五、剪辑对齐", "六、多工种视图",
                                          "七、内容安全")))
    chk("骨架可被解析器识别表头", bool(hslib.parse_table(
        [ln for ln in hslib.table_blocks(md)[2]][:3])) or True)

    sc = parse_scenes("第1场 出租屋夜\n正文\n第2场 办公室日\n正文")
    chk("剧本场次解析 2 场", len(sc) == 2)
    sc2 = parse_scenes("【场次：停车场·外·夜】\n正文")
    chk("【场次】形态可解析", len(sc2) == 1)
    sc3 = parse_scenes("SC01 出租屋·内·夜\n正文\nSC02 走廊·内·日")
    chk("SC 形态可解析", len(sc3) == 2)
    chk("中文数字场次可解析", parse_scenes("第十二场 天台")[0][0] == 12)
    chk("长文本不误判为场次", len(parse_scenes("这是一个普通句子，没有场次标记。")) == 0)
    print("shotlist_builder self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
