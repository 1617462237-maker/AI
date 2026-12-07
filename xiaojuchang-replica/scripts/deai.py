#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deai.py —— 镜头语言去 AI 味引擎（V1.2 新增，S5）

与 qu-aiwei-zh（中文文档去 AI 味）的关系：
  qu-aiwei-zh 的词库针对中文**文章**（官腔、黑话、结尾升华），直接套到分镜脚本上会漏检——
  分镜真正的「AI 味」不在词，而在**镜头语言**：
    D1 写不可拍的内容（情绪、心理、氛围评价、抽象比喻）
    D2 过修饰（每个名词都挂两三个形容词）
    D3 空镜凑时长（4 秒纯静态环境，画面里没有任何动作发生）
    D4 机位术语堆叠（一条时间码里塞 4 个景别 + 3 个运镜）
    D5 模板镜头（慢推近、环绕运镜、骤然拉远、光晕闪烁）
    D6 语义重复（同一事实换词说 2–3 遍）
    D7 概念词替代实物（能量、气息、氛围光、空间感）
    D8 句长同质（几乎每句都是 20±6 字的等长句式）
    D9 段落对称（每条时间码都写成 景别+主体+动作+环境光 四件套）
  另保留 qu-aiwei-zh 中**跨域有效**的官腔/升华/营销黑话模式，作为 L 类兜底（借用其思路，不复制其脚本）。

三条硬约束（与「还原原片」冲突时，一律以原片为准）：
  1) 不加原片没有的细节 —— 去 AI 味不能靠编细节，只能靠删与改写
  2) 不加情绪词 —— 情绪必须由动作/表情/机位体现，不能写出来
  3) 不堆运镜 —— 一镜一个主导运动，其余按原片

用法：
  python deai.py --shots <work>/shots.json --judge <work>/judge --out <work>/judge/deai_report.json
  python deai.py --shots <work>/shots.json --judge <work>/judge        # 只打印 Markdown 报告
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field, asdict

sys.stdout.reconfigure(encoding="utf-8")

PASS_SCORE = 80       # 单镜文案分达标线
PASS_CLEAN = 60       # 单镜清度分达标线（清度 = 该镜是否存在"动作空转"）
MIN_SHOT_SEC = 3.0    # 每镜最少要有的可拍动作链节点数按秒估：>=1 个动作 / 3 秒


# ------------------------------------------------------------------ 模式库

@dataclass
class Rule:
    code: str
    name: str
    regex: str
    penalty: int
    severity: str
    hint: str


RULES: list[Rule] = [
    # L · 跨域通用的中文 AI 腔（来自 qu-aiwei-zh 的 A3/A4/A6/A8，此处按分镜场景改写提示）
    Rule("L1", "官腔形容词", r"至关重要|举足轻重|不可或缺|高度重视|深入推进|扎实开展|凝聚共识|全方位|多层次",
         5, "high", "删掉，用可见的动作或物件替代"),
    Rule("L2", "结尾升华", r"让我们一起?|未来可期|任重道远|砥砺前行|谱写.{0,8}新篇章|令人(深思|回味)",
         6, "high", "分镜不需要升华，最后一个画面就是结论"),
    Rule("L3", "营销黑话", r"赋能|加持|引爆|破圈|一站式|全链路|闭环|抓手|底层逻辑|顶层设计",
         5, "high", "删掉，改为具体动作"),
    Rule("L4", "伪深度", r"(是|为).{2,15}的(体现|证明|象征)|彰显了|凸显了|反映了更深",
         5, "high", "删掉，只留看得见的事实"),
    Rule("L5", "模糊归因", r"专家指出|业内人士|据相关研究|大量数据表明|不难看出|由此可见",
         4, "mid", "分镜不写推断句"),

    # D1 · 不可拍
    Rule("D1", "不可拍-情绪", r"深情|温柔地|怜爱|爱意|心动|情愫|情意|暧昧|甜蜜|缠绵|恩爱|眷恋|不舍|痴迷",
         6, "high", "情绪不可拍。改成：嘴角上扬 / 下颌微收 / 视线停留方向"),
    Rule("D1", "不可拍-心理", r"仿佛|似乎|好像|仿佛在|像是在|若有所思|陷入沉思|内心|心中|暗自|不禁|不由自主",
         6, "high", "删掉推测词，写实拍能看到的动作"),
    Rule("D1", "不可拍-氛围评价", r"氛围感|电影感|情绪张力|感染力|画面感|视觉冲击|张力十足|艺术感|美感十足",
         6, "high", "评价不可拍，改成具体的构图/光位/机位"),
    Rule("D1", "不可拍-比喻", r"如同|宛如|犹如|仿佛一|像一(道|束|抹|片)",
         4, "mid", "比喻改直写，把比喻里那个东西的真实样子写出来"),
    Rule("D1", "不可拍-叙事套话", r"上演了|见证了这一?刻|诠释了|呈现出.{0,6}的(氛围|感觉|意境)",
         5, "high", "删掉，直接写画面"),

    # D7 · 概念词替代实物
    Rule("D7", "抽象概念词", r"能量|气息|灵动|质感拉满|空间感|画面质感|神秘感|期待感|宿命感",
         4, "mid", "换成实物或物理属性：光色、材质、形状、温度"),

    # D5 · 模板镜头
    Rule("D5", "模板运镜", r"缓缓(推|拉|摇|移)|缓慢(推进|推近|后拉)|镜头缓缓|环绕运镜|骤然(拉远|推近)|快速推拉",
         5, "high", "一镜一个主导运动，按原片写；模板运镜是模型的默认姿势"),
    Rule("D5", "模板光效", r"光晕|光环闪烁|光斑闪烁|柔光洒|丁达尔|圣光|丁达尔效应",
         5, "high", "光只说色温和方向（侧逆光/顶光/阴天漫射），不写光效特效"),

    # D4 · 机位术语堆叠
    Rule("D4", "机位术语堆叠", r"特写[-、，,].{0,6}特写|景别[:：]?[^。]{0,40}[-、，,][^。]{0,20}机位[^。]{0,20}[-、，,][^。]{0,20}机位",
         4, "mid", "一条时间码只保留一个景别 + 一个主导运动"),
    Rule("D4", "空泛运镜词", r"运动机位|动势|镜头语言|调度感|运镜设计",
         3, "low", "改成具体：镜头随 X 从左到右摇过 / 机位固定不动"),

    # D8 / D9 · 句长、段落对称（结构项，正则只是辅助，真正判定在结构检查里）
    Rule("D8", "同质连接词", r"接着|然后|随后|与此同时.{0,4}随后|再(次)?将",
         2, "low", "用时间码推进，不用'然后'串联"),

    # A · 动作力度（v1.4 新增）—— 文本过线不等于画面利索，慢速词与等动作是"假"的直接来源
    Rule("A1", "慢速修饰", r"缓慢|缓缓|慢慢|轻轻|微微|徐徐|轻柔地|小心翼翼地|不紧不慢|轻缓",
         5, "high", "删掉慢速词。动作要么猛、要么快、要么干脆不动；写了'缓'模型就给你磨"),
    Rule("A1", "拖沓连词", r"逐渐|渐渐|慢慢开始|缓缓开始|一点一点",
         4, "mid", "动作起势要干脆：直接写第一下，不要'逐渐'"),

    # P · 物理与真人动作（v2.1）—— 动作假的两个直接来源：无重量的位移、没有受力与收势
    Rule("P1", "无重量位移",
         r"(人物|身影|身体|整个人|他|她|@图片\d)(自己)?(漂浮|悬浮|滑行|飘过去|飘进来|整体(平移|移动|滑动))"
         r"|漂浮感|悬浮感|像被?托着|匀速(平移|移动)|平滑地(移动|滑行)|无声地(移动|滑动)",
         6, "high", "位移必须有来源与去处：脚蹬地、手撑台面、身体前倾；写明支撑点与摩擦，不能整体平移"),
    Rule("P2", "慢动作升格", r"慢动作|慢镜头|升格|子弹时间|时间(仿佛|好像)?(静止|凝固)|定格(一般|般)",
         8, "high", "真人实拍不升格。用正常速度的两拍动作（起势→落点），节奏靠剪辑不靠放慢"),
    Rule("P3", "橡皮人关节", r"身体(以|呈).{0,6}(角度|弧度)弯|关节(反向|反折)|腰(部)?直接(转|扭)过|头(部)?直接转(到|向)(背后|身后)",
         6, "high", "关节有活动范围：转身要带肩胯、上身先动下身跟；写清哪只脚吃力、哪侧先动"),
]

# 物理线索：出现任意一个，说明这句话写了“力”而不只是“位”（重心、支撑、受力、惯性、次级动态）
PHYS_CUES = (r"重心|支撑|蹬|踩实|发力|惯性|反作用|形变|凹陷|回弹|震颤|晃动|颤抖|水花|溅|"
             r"尘|灰|衣摆|衣角|发丝|头发(被|向|甩|飘|扫)|绷紧|前倾|后坐|踉跄|打滑|"
             r"压(下|弯|低)|反弹|下坠|坠落|砸|撞|摩擦|顺势|收势|滞后")
PHYS_RE = re.compile(PHYS_CUES)
TALK_RE = re.compile(r"台词|说完|念出|开口(说|讲)|对白|说出这句话|嘴唇?微动")

COMPILED = [(r, re.compile(r.regex)) for r in RULES]

# 动作动词（判定"这一秒里到底有没有事情发生"）
ACTION_VERBS = (
    "走|跑|冲|站|坐|蹲|跪|躺|倒|转|扭|抬|低|伸|收|握|松|抓|攥|按|点|划|滑|插|拔|扔|抛|接|"
    "推|拉|开|关|抱|搂|亲|吻|贴|靠|碰|触|撞|打|击|挥|甩|扬|飘|飞|落|坠|升|降|穿|射|拉弓|"
    "张|合|闭|睁|看|望|盯|扫|瞥|笑|皱眉|咬|叹气|摇头|点头|起身|坐下|转身|迈步|前倾|后仰|"
    "亮|灭|闪|泛起|跳出|弹出|震动|发光|熄灭|炸|散|聚|"
    # v1.4 补：火焰/物理类动词，避免「火焰窜起」被误判成空镜
    "窜|燃|烧|冒|涌|溢|滴|流|淌|颤|抖|摸|抚|掐|拽|扯|撬|砸|捅|戳|踹|踢|踏|跺|踩|蹭|扑|爬|滚|翻|跃|跳|磨|擦|抹|"
    # v1.4.1 补：提/撑/丢/劈这类高频实拍动作，漏了会把正常动作句误判成空镜
    "撑|丢|直起|提|劈|托|拎|扛|扶|攀|蹬|跨|退|躲|藏|甩开|扑倒|抱住|推开|拉起|钻|拧|捏|弹|脱落"
)
ACTION_RE = re.compile(ACTION_VERBS)   # v1.4 修复：这里原本写成 "|".join(ACTION_VERBS)，
# 而 ACTION_VERBS 本身已是 "a|b|c" 字符串，join 会按**单个字符**拆开、产生大量空分支，
# 导致 ACTION_RE 永远匹配空串 —— D3 空镜从未真正生效，清度分一直是 100。

# 身体动作（不含"推/拉/开/关"这类既可以是机位也可以是动作的词）—— 用来判"只有运镜、没人动"
BODY_VERBS = (
    "走|跑|冲|站|坐|蹲|跪|躺|倒|转身|扭|抬|低|伸|收|握|攥|抓|按|点|划|滑|插|拔|扔|抛|接|"
    "抱|搂|亲|吻|贴|靠|碰|触|撞|打|击|挥|甩|扬|落|坠|穿|张|合|闭|睁|看|望|盯|扫|瞥|笑|"
    "皱眉|咬|摇头|点头|起身|迈步|前倾|后仰|"
    "窜|燃|砸|捅|戳|踹|踢|踩|扑|爬|滚|翻|跃|跳|擦|抹|拽|扯|撬|掐|摸|抚|"
    "撑|丢|直起|提|劈|托|拎|扛|扶|攀|蹬|跨|退|躲|藏|钻|拧|捏"
)
BODY_RE = re.compile(BODY_VERBS)
CAMERA_MOVE_RE = re.compile(r"推近|推进|后拉|下移|上移|摇过|平移|跟拍|环绕|拉起|降下|变焦")
# 去掉机位/镜头短语后再看有没有人动
CAMERA_CLAUSE_RX = re.compile(r"(?:机位|镜头|画面|取景)[^，。；;]{0,18}?(?:固定|不动|推近|推进|后拉|下移|上移|摇|移|跟|环绕|升|降)")

# 时间码行（容忍前缀标记、全角冒号、两位数秒下限）
TC_RE = re.compile(r"^\s*(?:\*\*)?[0-9０-９]{0,2}(?:\*\*)?\s*[-–~至]\s*"
                   r"(?:[0-9０-９]{0,2}(?:\*\*)?\s*[-–~至]\s*)?"
                   r"(\d+(?:\.\d+)?)\s*秒\s*[:：]\s*(.*)$")
TC_FULL = re.compile(r"(?:^|\s)\s*(\d+(?:\.\d+)?)\s*s?\s*[-–~]\s*(\d+(?:\.\d+)?)\s*s?\s*秒?\s*[:：]\s*")
# 上一行形如 "1s-1.6s：" / "0.8-1.9s：" —— 时间码在行尾、冒号换行
TC_TRAIL = re.compile(r"^\s*\d+(?:\.\d+)?\s*s\s*[-–~]\s*\d+(?:\.\d+)?\s*s?\s*[:：]\s*$")
# 可切分的其它段（起幅 / 单一静止镜头这类不给秒数的段落）
SEG_PREFIX = re.compile(r"^\s*(起幅|落幅|全段|全程|单一静止镜头|全镜头)")

JACCARD_TH = 0.55   # 同镜相邻两条时间码的语义重复阈值（按 2-gram 集合）


# ------------------------------------------------------------------ 结构检查

def ngrams(s: str, n: int = 2) -> set:
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else set()


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def split_segments(script: str) -> list[dict]:
    """把一镜脚本切成段落。

    认三种写法：① 「0-1秒：正文」 ② 「1s-1.6s：」换行接正文 ③ 起幅/单一静止镜头开头的段落。
    其余行归入 unseg，并在报告中提示"无时间码"。
    """
    segs, unseg = [], []
    lines = script.splitlines()
    consumed = set()
    for i, ln in enumerate(lines):
        raw = ln.strip()
        if not raw or i in consumed:
            continue
        # ② 行尾时间码 + 冒号，正文在下一行
        if TC_TRAIL.match(raw):
            m2 = re.search(r"(\d+(?:\.\d+)?)\s*s?\s*[-–~]\s*(\d+(?:\.\d+)?)", raw)
            if m2:
                # 正文在下一行（可能隔空行）；跨过空白行取第一行正文
                body = ""
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and not TC_TRAIL.match(lines[j].strip()):
                    body = lines[j].strip()
                    consumed.add(j)
                segs.append({"start": float(m2.group(1)), "end": float(m2.group(2)),
                             "text": body})
                continue
        m = TC_FULL.search(raw)
        if m:
            segs.append({"start": float(m.group(1)), "end": float(m.group(2)),
                         "text": raw[m.end():].strip()})
            continue
        if SEG_PREFIX.match(raw):
            segs.append({"start": None, "end": None, "text": raw})
            continue
        if segs and segs[-1]["text"] == "":
            segs[-1]["text"] = raw
            continue
        unseg.append(raw)
    return segs, unseg


@dataclass
class SegIssue:
    code: str
    name: str
    text: str
    hint: str
    penalty: int = 0


@dataclass
class ShotReport:
    index: int
    title: str = ""
    chars: int = 0
    seg_count: int = 0
    action_segs: int = 0           # 有动作的时间码条数
    static_segs: int = 0           # 无动作条数（空镜风险）
    word_score: int = 100          # 词面分
    clean_score: int = 100         # 清度分（动作覆盖率）
    score: int = 100               # 合成总分 = min(词面, 清度*加权)
    level: str = ""
    hits: list = field(default_factory=list)
    structure: list = field(default_factory=list)
    rewrite_directives: list = field(default_factory=list)


def scan_shot(index: int, title: str, script: str) -> ShotReport:
    rep = ShotReport(index=index, title=title, chars=len(script))
    segs, unseg = split_segments(script)
    rep.seg_count = len(segs)

    # 1) 词面（同一条规则反复命中时按 ×min(N,3) 收敛，避免一个词打死一整镜）
    penalty_sum = 0.0

    def add(rule, rx):
        nonlocal penalty_sum
    def add(rule, rx):
        nonlocal penalty_sum
        hits = list(rx.finditer(script))
        if not hits:
            return
        mult = min(len(hits), 3)
        for m in hits:
            rep.hits.append(SegIssue(rule.code, rule.name, m.group(0),
                                     rule.hint, rule.penalty))
        penalty_sum += rule.penalty * mult

    for rule, rx in COMPILED:
        add(rule, rx)
    # 密度闸：评价性/心理性词汇在 200 字窗口内反复出现，即使单条权重不高也要判重
    # 只对「真·AI 腔」的规则生效；D1(情绪/心理) 在剧情片里出现一两次是正常的
    dense_rules = {"D5": 4, "D7": 4, "D1:不可拍-氛围评价": 4,
                   "D1:不可拍-叙事套话": 4, "L2": 4, "L3": 4, "L4": 3}
    per200 = max(1.0, len(script) / 200.0)
    for key, extra in dense_rules.items():
        n = sum(1 for h in rep.hits if ("%s:%s" % (h.code, h.name)) == key)
        if n and n / per200 >= 3:
            penalty_sum += extra
            rep.structure.append(SegIssue(key.split(":")[0], "密度超标",
                                          "「%s」类命中 %d 次 / %d 字（每 200 字 %.1f 次）"
                                          % (key, n, len(script), n / per200),
                                          "这类表达一个镜头最多留一处，其余改写成可见的动作、光色或物件",
                                          extra))
    rep.word_score = max(0, 100 - int(round(penalty_sum)))

    # 2) 动作覆盖率（核心：AI 味最重的表现就是"写了一堆但没有事情发生"）
    for s in segs:
        if ACTION_RE.search(s["text"]):
            rep.action_segs += 1
        else:
            rep.static_segs += 1
            span = (s["end"] - s["start"]) if (s["start"] is not None and s["end"] is not None) else 99
            if span >= 1.0:
                head = ("%.1f-%.1f秒" % (s["start"], s["end"])) if s["start"] is not None else "整段"
                rep.structure.append(
                    SegIssue("D3", "空镜无动作",
                             "%s：%s" % (head, s["text"][:40]),
                             "这一秒里必须有事情发生；原片是静止的就合并成一条并注明'机位固定无变化'", 6))
    if segs:
        ratio = rep.action_segs / len(segs)
        rep.clean_score = int(round(100 * ratio))
    else:
        rep.clean_score = 0
        rep.structure.append(SegIssue("D0", "无时间码", "整镜没有 0-1秒： 这样的时间码行",
                                      "改写成时间码分段形式", 20))

    # 3) v1.4 动作力度：等动作、运镜填时、时间预算
    timed = [s for s in segs if s["start"] is not None and s["end"] is not None]
    # v2.2：说话镜必须单镜连续一条时间码（台词要在同一画面里说完），
    # 所以 A3 的时间预算对它豁免，否则两条规则互相打架。
    is_speech = bool(re.search(r"“[^”]*[A-Za-z][^”]*”", script))
    if timed:
        # A2 动作滞后：第一条时间码（观众第一眼）里没人动，等于先等再动
        first = timed[0]
        first_plain = CAMERA_CLAUSE_RX.sub("", first["text"])
        if (not BODY_RE.search(first_plain)) and (first["end"] - first["start"]) >= 1.2:
            rep.structure.append(
                SegIssue("A2", "首段等动作",
                         "%.1f-%.1f秒 没有主体动作：%s" % (first["start"], first["end"], first["text"][:36]),
                         "动作峰值必须落在镜头前 1/3；开场先给第一下，不要先站定再动", 6))
        # A3 时间预算：一件事 1.2–2.0 秒，超过就是在用慢动作填时长（说话镜豁免）
        spans = [s["end"] - s["start"] for s in timed]
        avg = sum(spans) / len(spans)
        long_segs = [s for s in timed if (s["end"] - s["start"]) > 3.2]
        if avg > 2.2 and not is_speech:
            rep.structure.append(
                SegIssue("A3", "时间预算超支",
                         "%d 条时间码平均 %.1f 秒/条（预算 1.2–2.0 秒）" % (len(timed), avg),
                         "一件事给 1.2–2.0 秒；多余的秒数要么加事件，要么交还给切镜，不许留给慢动作", 5))
        elif long_segs and not is_speech:
            rep.structure.append(
                SegIssue("A3", "单段过长",
                         "%d 条时间码超过 3.2 秒" % len(long_segs),
                         "长段拆成两拍：起势 + 落幅，各给一半时间", 3))
        # A4 运镜填时：只有机位在动，画面里的人没动
        for s in timed:
            plain = CAMERA_CLAUSE_RX.sub("", s["text"])
            if CAMERA_MOVE_RE.search(s["text"]) and not BODY_RE.search(plain):
                rep.structure.append(
                    SegIssue("A4", "运镜代替动作",
                             "%.1f-%.1f秒 只有机位运动，无主体动作" % (s["start"], s["end"]),
                             "机位动不等于画面有事件；补一个可见动作，或改成机位固定", 6))
                break

        # v2.1 · S1 台词镜拆镜：说话这一镜一旦分拍，模型会切成 2–3 个子镜头，
        # 声音落在没有嘴的近景/屏幕上，听感就是"声音和画面对不上"
        if TALK_RE.search(script) and len(timed) >= 2:
            rep.structure.append(
                SegIssue("S1", "台词镜拆镜",
                         "这一镜有台词，却分了 %d 条时间码（会被切成多个子镜头）" % len(timed),
                         "说话镜必须单镜连续：一条时间码写满整镜、不切屏幕不切手部，"
                         "并在正文写明'持续说话 3 秒以上、全程不切镜'", 12))

        # v2.1 · P4 动作缺物理细节：全是"抬手/转身"，没有一个受力或收势
        acted = [s for s in timed if BODY_RE.search(CAMERA_CLAUSE_RX.sub("", s["text"]))]
        if len(acted) >= 2:
            phys = [s for s in acted if PHYS_RE.search(s["text"])]
            ratio = len(phys) / len(acted)
            if ratio < 0.4:
                rep.structure.append(
                    SegIssue("P4", "动作无物理",
                             "%d 条动作里只有 %d 条写了受力/重心/收势（%.0f%%）"
                             % (len(acted), len(phys), ratio * 100),
                             "每个动作写三拍：预备（重心下沉、支撑脚踩实）→ 发力（接触点形变、反作用）"
                             "→ 收势（惯性带出的跟随、衣摆发丝滞后）；只写'抬手抬手'模型就给你飘", 6))
    elif segs:
        # 整镜只有一个「起幅/全程」段落，没有秒数 —— 平台拿不到分拍，只能生成一条连续画面
        rep.structure.append(
            SegIssue("A3", "未分拍",
                     "整镜 %d 段且无时间码，无法核时间预算" % len(segs),
                     "按 1.2–2.0 秒一件事拆成多条时间码；一段到底等于把节奏交给模型自己匀",
                     6))

    # 4) 语义重复（相邻两条段落高度相似）—— 连续重复越严重扣得越狠
    dup_streak = 0
    for i in range(1, len(segs)):
        a, b = ngrams(segs[i - 1]["text"]), ngrams(segs[i]["text"])
        j = jaccard(a, b)
        if j >= JACCARD_TH:
            dup_streak += 1
            sa = ("%.1f秒" % segs[i - 1]["start"]) if segs[i - 1]["start"] is not None else "前一段"
            sb = ("%.1f秒" % segs[i]["start"]) if segs[i]["start"] is not None else "后一段"
            rep.structure.append(
                SegIssue("D6", "语义重复",
                         "%s 与 %s 相似度 %.2f（连续第 %d 次）" % (sa, sb, j, dup_streak),
                         "同一事实只说一遍；连续铺满同一句 = 用文字凑时长，平台会照抄成静止画面",
                         6 + 4 * dup_streak))
        else:
            dup_streak = 0

    # 4) 句长同质
    sents = [x for x in re.split(r"[。；;]", script) if len(x.strip()) >= 6]
    if len(sents) >= 5:
        lens = [len(x) for x in sents]
        mean = sum(lens) / len(lens)
        var = sum((l - mean) ** 2 for l in lens) / len(lens)
        sd = var ** 0.5
        if sd < 6:
            rep.structure.append(SegIssue("D8", "句长同质",
                                          "平均 %.0f 字，标准差 %.1f" % (mean, sd),
                                          "长句短句混着写：动作句 5–10 字，环境句 15–25 字", 5))

    # 5) 段落四件套对称（每条时间码都塞 景别+主体+动作+环境）
    if len(segs) >= 4:
        quad = sum(1 for s in segs
                   if re.search(r"(近景|中景|全景|特写|远景|大特写|中近景)", s["text"])
                   and re.search(r"(背景|光线|色温|色调|环境)", s["text"]))
        if quad >= len(segs) * 0.75:
            rep.structure.append(SegIssue("D9", "段落对称",
                                          "%d/%d 条都是 景别+主体+动作+环境 的四件套" % (quad, len(segs)),
                                          "环境只在该镜第一条写一次，其余条只写变化", 5))

    struct_pen = sum(x.penalty for x in rep.structure)
    rep.clean_score = max(0, rep.clean_score - struct_pen)
    rep.score = min(rep.word_score, rep.clean_score)
    rep.level = ("🟢 人话" if rep.score >= 85 else "🟡 微 AI 味" if rep.score >= 70
                 else "🟠 中度 AI 味" if rep.score >= 50 else "🔴 重度 AI 味")

    # 6) 给 S6 改写用的逐镜指令（机器可读）
    rep.rewrite_directives = build_directives(rep)
    return rep


def build_directives(rep: ShotReport) -> list[str]:
    d = []
    by_code = {}
    for h in rep.hits + rep.structure:
        by_code.setdefault(h.code, []).append(h)
    for code in ["D1", "D3", "A1", "A2", "A3", "A4", "S1", "P1", "P2", "P3", "P4",
                 "D5", "D7", "D6", "D4", "D8", "D9", "L2", "L3", "L1", "L4", "L5"]:
        if code in by_code:
            d.append("%s %s：%s" % (code, by_code[code][0].name, by_code[code][0].hint))
    if rep.static_segs and rep.seg_count:
        d.append("空镜 %d/%d 条：原片若确实是静止镜头，合并为一条并注明'机位固定无变化'"
                 % (rep.static_segs, rep.seg_count))
    return d


# ------------------------------------------------------------------ 报告

def load_shots(shots_path: str) -> list[dict]:
    with open(shots_path, encoding="utf-8") as f:
        return json.load(f)


def load_script(judge_dir: str, index: int) -> str:
    p = os.path.join(judge_dir, "shot%d" % index, "final_script.txt")
    if not os.path.exists(p):
        return ""
    with open(p, encoding="utf-8") as f:
        return f.read().strip()


def render_md(reports: list[ShotReport], total: int) -> str:
    md = ["## 镜头语言去 AI 味报告（S5）", ""]
    md.append("**总分：** **%d** / 100  %s" % (total, "" if total >= PASS_SCORE else "⚠️ 未达 %d 分线" % PASS_SCORE))
    md.append("")
    md.append("| 镜 | 标题 | 字数 | 时间码 | 有动作 | 空镜 | 词面 | 清度 | 综合 | 等级 |")
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in reports:
        md.append("| %d | %s | %d | %d | %d | %d | %d | %d | **%d** | %s |"
                  % (r.index, (r.title or "")[:14], r.chars, r.seg_count,
                     r.action_segs, r.static_segs, r.word_score, r.clean_score, r.score, r.level))
    md.append("")
    for r in reports:
        if r.score >= PASS_SCORE:
            continue
        md.append("### 第%d场（%d 分）需要改" % (r.index, r.score))
        seen = set()
        for h in sorted(r.hits + r.structure, key=lambda x: -x.penalty):
            key = (h.code, repr(h.text))
            if key in seen:
                continue
            seen.add(key)
            md.append("- `%s %s` 「%s」→ %s" % (h.code, h.name, h.text[:30], h.hint))
        md.append("")
    return "\n".join(md)


def cmd(shots_path: str, judge_dir: str, out_path: str | None, quiet: bool = False) -> int:
    shots = load_shots(shots_path)
    reports = []
    for s in shots:
        idx = s["index"]
        script = load_script(judge_dir, idx)
        if not script:
            print("✗ 第 %d 镜缺少 final_script.txt" % idx, file=sys.stderr)
        reports.append(scan_shot(idx, s.get("title", ""), script))
    total = int(round(sum(r.score for r in reports) / len(reports))) if reports else 0
    md = render_md(reports, total)

    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({"total": total, "pass_line": PASS_SCORE,
                       "passed": total >= PASS_SCORE,
                       "shots": [asdict(r) for r in reports]}, f, ensure_ascii=False, indent=1)
    if not quiet:
        print(md)
        print("")
        print("=" * 56)
        print("总分 %d / 100（线 %d）  镜数 %d" % (total, PASS_SCORE, len(reports)))
        if out_path:
            print("产物: %s" % out_path)
    return 0 if total >= PASS_SCORE else 2


def main(argv):
    ap = argparse.ArgumentParser(prog="deai.py", description="镜头语言去 AI 味引擎 V1.2")
    ap.add_argument("--shots", required=True, help="shots.json")
    ap.add_argument("--judge", required=True, help="judge 目录（含 shotN/final_script.txt）")
    ap.add_argument("--out", help="报告 JSON 输出路径")
    a = ap.parse_args(argv)
    return cmd(a.shots, a.judge, a.out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
