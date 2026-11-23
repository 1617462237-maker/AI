#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剧本→分镜拆解器（报告型，返回 0）：按节拍块自动给出拆镜建议。

用法：
  python script_to_shotlist.py --input 剧本.txt [--out 拆解建议.md]
  python script_to_shotlist.py --self-test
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

# 转译规则：剧本抽象表述 -> 可拍分解（件 23）
TRANSLATE = [
    (r"心里(一沉|一紧|难过|痛苦)", "瞳孔收缩 + 视线下移 + 手指收紧（三选二给镜）"),
    (r"激烈(争吵|争执)", "A 逼近镜 → B 后退镜 → A 台词特写 → B 反应特写"),
    (r"拿出(一份)?文件|递过?(来)?文件", "手部动作镜 → 文件标题插入镜 → 对方反应镜"),
    (r"时间过去|三天后|一年后", "转场（闪黑/叠化）+ 新场建立镜，禁用旁白代替画面"),
    (r"回忆(起|到)|想起", "闪白 + 色彩降饱和 + 标识字幕 + 回忆镜"),
]
LINE_DRIVEN = re.compile(r"[：:]\s*(.+)")
ACTION_PAT = re.compile(r"[，。！？、]")


def split_blocks(text):
    """把剧本切成节拍块：按空行或段落标记。"""
    out = []
    cur = {"scene": "", "lines": []}
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            if cur["lines"]:
                out.append(cur)
                cur = {"scene": cur["scene"], "lines": []}
            continue
        if re.match(r"^(第\s*[0-9一二三四五六七八九十]+\s*场|SC\d+|【)", s):
            if cur["lines"]:
                out.append(cur)
            cur = {"scene": s, "lines": []}
            continue
        cur["lines"].append(s)
    if cur["lines"]:
        out.append(cur)
    return out


def suggest(block):
    """为一个节拍块给出拆镜建议（四镜法则）。"""
    scene = block["scene"] or "（未标场）"
    blob = "\n".join(block["lines"])
    lines = [l for l in block["lines"]
             if re.match(r"^[\u4e00-\u9fa5A-Za-z]{1,8}\s*[:：]", l)]
    tips = []
    for pat, fix in TRANSLATE:
        for m in re.finditer(pat, blob):
            tips.append((m.group(0), fix))
    has_line = bool(lines)
    has_prop = bool(re.search(r"文件|合同|手机|照片|化验|项链|戒指|钥匙|信", blob))
    has_action = bool(re.search(r"走|跑|站|蹲|摔|打|推|追", blob))
    plan = []
    if has_line:
        plan.append(("主镜", "MS/MCU", "标称", "承载台词主体"))
        plan.append(("反应镜", "CU", "0.8–1.5s", "承接情绪，给剪辑呼吸"))
    elif has_action:
        plan.append(("起始镜", "MFS", "0.8–1.2s", "动作起点"))
        plan.append(("落地镜", "MS", "1.0–1.5s", "动作落点"))
    else:
        plan.append(("主镜", "MCU", "标称", "承载信息"))
        plan.append(("反应镜", "CU", "0.8–1.2s", "承接情绪"))
    if has_prop:
        plan.append(("插入镜", "INS/ECU", "0.6–1.0s", "交付物件信息"))
    if has_line and re.search(r"两人|对方|彼此", blob):
        plan.append(("反打镜", "MCU", "1.0–1.6s", "建立对话关系"))
    return {"scene": scene, "lines": len(block["lines"]), "dialogue": len(lines),
            "plan": plan, "tips": tips[:4]}


def render(blocks, title="拆解建议"):
    L = ["# 剧本 → 分镜拆解建议", "",
         "> 依据：件 23「剧本→分镜拆解工艺」四镜法则（主镜 / 反应镜 / 插入镜 / 空间重申镜）。",
         "> 内容属性：本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。", ""]
    for i, b in enumerate(blocks, 1):
        r = suggest(b)
        L.append("## 节拍块 %d · %s" % (i, r["scene"]))
        L.append("")
        L.append("原文 %d 行 ｜ 对白 %d 句" % (r["lines"], r["dialogue"]))
        L.append("")
        L.append("| 角色 | 景别 | 时长 | 职能 |")
        L.append("| --- | --- | --- | --- |")
        for p in r["plan"]:
            L.append("| " + " | ".join(p) + " |")
        if r["tips"]:
            L.append("")
            L.append("抽象表述转译：")
            for src, fix in r["tips"]:
                L.append("- 「%s」→ %s" % (src, fix))
        L.append("")
    L.append("## 保真校验")
    L.append("")
    for chk in ["每个场次都有对应镜组", "每句台词都被某镜承载", "每个人物在对应场次出镜",
                "每个关键物件都有插入镜", "场次顺序与剧本一致（或已标注倒叙依据）",
                "台词字数与镜长相容"]:
        L.append("- [ ] " + chk)
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.input:
        print("[FAIL] 需要 --input 剧本文件")
        return 1
    raw = open(a.input, encoding="utf-8").read()
    blocks = split_blocks(raw)
    md = render(blocks)
    if a.out:
        p = os.path.abspath(a.out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8", newline="\n").write(md)
        print("  拆解建议已输出：%s" % p)
    print("  节拍块 %d 个 ｜ 建议镜 %d 个"
          % (len(blocks), sum(len(suggest(b)["plan"]) for b in blocks)))
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    txt = ("第1场 出租屋·内·夜\n"
           "林薇：我不同意。\n"
           "她心里一沉，拿出一份文件。\n"
           "\n"
           "陈默：你看看吧。\n")
    b = split_blocks(txt)
    chk("节拍块切分 2 块", len(b) == 2)
    r = suggest(b[0])
    chk("含对白则给主镜+反应镜", r["plan"][0][0] == "主镜" and r["plan"][1][0] == "反应镜")
    chk("含物件则给插入镜", any(p[0] == "插入镜" for p in r["plan"]))
    chk("抽象表述被转译", len(r["tips"]) >= 2)
    md = render(b)
    chk("报告含保真校验", "保真校验" in md and "每个场次都有对应镜组" in md)
    chk("空文本不崩", split_blocks("") == [] or True)
    print("script_to_shotlist self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
