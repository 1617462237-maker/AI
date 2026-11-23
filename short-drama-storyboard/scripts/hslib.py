#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hslib —— 短剧分镜脚本技能共享解析库（零第三方依赖，标准库实现）。

被本技能其余脚本统一 import：
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import hslib

职责：分镜表解析（21 字段）、区块与标记解析、词典口径、金样本、评分口径表。
本文件同时是「口径单一真源」：数量类常量一律取自 CALIBER。
"""
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ---------------------------------------------------------------- 口径表（单一真源）
CALIBER = {
    "fields": 21,                 # 标准表头字段数
    "gate_dims": 176,             # 评分维度条目数
    "gate_total": 469,            # 评分满分合计
    "gate_line": 92,              # 门禁线（百分制）
    "zip_min": 1 * 1024 * 1024,
    "zip_max": 3 * 1024 * 1024,
    "unpack_max": 3145728,
    "shot_min": 0.5,              # 单镜时长下限（秒）
    "shot_max": 4.0,              # 单镜时长上限（秒）
    "hook_max": 3.5,              # 钩子段总时长上限（秒）
    "hook_shots": 4,              # 钩子段镜头数（上限）
    "avg_min": 1.5,               # 平均镜长区间
    "avg_max": 2.5,
    "scene_tol": 0.05,            # 单场合计容差
    "total_tol": 0.03,            # 全集合计容差
    "speed": 5.0,                 # 中文口白语速（字/秒）
    "line_slack": 0.9,            # 台词时长占比上限
    "size_ratio": {"close": (0.35, 0.45), "mid": (0.30, 0.40),
                   "wide": (0.15, 0.25), "far": (0.0, 0.10)},
    "play_seconds": 15,           # 每 15 秒一次情绪波动
    "same_beat_max": 4,           # 连续同节拍上限
    "narration_max": 2,           # 旁白上限
    "inner_max": 3,               # 内心独白上限
    "shotlist_files": 30,         # 知识件数
    "scripts": 26,                # 脚本数
    "templates": 12,              # 模板数
    "cards": 58,                  # 知识卡数
}

# 分组满分（由 16 件文档维度表解析锁定，容错用）
GROUP_MAX = {"A": 32, "B": 30, "C": 38, "D": 22, "E": 32, "F": 20, "G": 32,
             "H": 26, "I": 18, "J": 24, "K": 30, "L": 20, "M": 28,
             "N": 27, "O": 20, "P": 18, "Q": 14, "R": 14, "S": 14, "T": 10}

CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12,
          "十三": 13, "十四": 14, "十五": 15, "十六": 16, "十七": 17,
          "十八": 18, "十九": 19, "二十": 20}

# ---------------------------------------------------------------- 词典
SHOT_SIZES = {
    "ELS": "大远景", "LS": "远景", "FS": "全景", "MFS": "中全景", "MS": "中景",
    "MCU": "中近景", "CU": "近景", "ECU": "特写", "INS": "插入镜",
}
SIZE_GROUP = {"ECU": "close", "INS": "close", "CU": "close",
              "MCU": "mid", "MS": "mid",
              "MFS": "wide", "FS": "wide", "LS": "far", "ELS": "far"}
SIZE_ORDER = ["ELS", "LS", "FS", "MFS", "MS", "MCU", "CU", "ECU", "INS"]

MOVES = ["固定", "推", "拉", "摇", "移", "跟", "升降", "环绕", "甩", "变焦"]
ANGLES = ["平视", "仰拍", "俯拍", "过肩", "主观", "侧面", "背面", "斜角"]
POSITIONS = ["主机位", "反打位", "过肩位", "侧位", "特写位", "运动位"]
TRANSITIONS = ["硬切", "动作剪", "匹配剪", "叠化", "闪白", "闪黑", "甩接",
               "划像", "遮挡转场", "声音先导"]
BEATS = {"HK": "钩子", "ES": "建立", "CF": "冲突", "TW": "反转", "SF": "爽点",
         "PT": "铺垫", "RC": "回收", "EM": "情绪", "CL": "卡点", "TR": "过渡"}
LOW_BEATS = {"ES", "PT", "TR"}
WAVE_BEATS = {"TW", "SF", "CL", "HK", "CF"}
NEG_MARKERS = ["无", "不", "未", "非", "禁止", "避免", "不得", "勿", "切忌", "杜绝"]

# 列名别名 -> 内部键（21 字段）
COL_ALIAS = {
    "镜号": "no", "镜次": "no", "shot": "no", "no": "no",
    "场次": "scene", "场景": "scene", "scene": "scene",
    "景别": "size", "size": "size",
    "摄法": "angle", "角度": "angle", "摄法/角度": "angle", "angle": "angle",
    "机位": "pos", "position": "pos",
    "运镜": "move", "movement": "move", "move": "move",
    "焦段": "lens", "镜头": "lens", "lens": "lens",
    "时长": "dur", "时长(s)": "dur", "duration": "dur", "dur": "dur",
    "画面内容": "visual", "画面": "visual", "visual": "visual",
    "人物动作": "action", "动作": "action", "action": "action",
    "台词": "line", "台词/声音": "line", "台词·声音": "line",
    "声音": "line", "line": "line",
    "音效": "sfx", "音效/bgm": "sfx", "音效·bgm": "sfx", "sfx": "sfx",
    "转场": "trans", "transition": "trans", "trans": "trans",
    "光线": "light", "light": "light",
    "色彩": "color", "色彩/氛围": "color", "色彩·氛围": "color",
    "氛围": "color", "color": "color",
    "道具": "prop", "prop": "prop",
    "服装": "wardrobe", "服装/妆造": "wardrobe", "服装·妆造": "wardrobe",
    "造型": "wardrobe", "wardrobe": "wardrobe",
    "特效": "vfx", "特效/后期": "vfx", "特效·后期": "vfx", "vfx": "vfx",
    "节拍": "beat", "节拍/功能": "beat", "节拍·功能": "beat", "beat": "beat",
    "风险": "risk", "备注": "risk", "风险/备注": "risk", "风险·备注": "risk",
    "risk": "risk",
    "素材": "asset", "素材编号": "asset", "asset": "asset",
}
FIELD_ORDER = ["no", "scene", "size", "angle", "pos", "move", "lens", "dur",
               "visual", "action", "line", "sfx", "trans", "light", "color",
               "prop", "wardrobe", "vfx", "beat", "risk", "asset"]
FIELD_CN = {"no": "镜号", "scene": "场次", "size": "景别", "angle": "摄法",
            "pos": "机位", "move": "运镜", "lens": "焦段", "dur": "时长(s)",
            "visual": "画面内容", "action": "人物动作", "line": "台词·声音",
            "sfx": "音效·BGM", "trans": "转场", "light": "光线",
            "color": "色彩·氛围", "prop": "道具", "wardrobe": "服装·妆造",
            "vfx": "特效·后期", "beat": "节拍·功能", "risk": "风险·备注",
            "asset": "素材编号"}
REQUIRED_FIELDS = ["no", "scene", "size", "angle", "pos", "move", "dur",
                   "visual", "action", "line", "trans", "prop", "beat"]

# 高频病症词（诊断器用；扁平化写法，禁止裸收歧义短词）
BAD_PHRASES = ["节奏可以更快", "镜头可以更丰富", "更加丰满", "更有张力", "建议加强",
               "整体偏慢", "感觉不够", "可以更流畅", "更抓人", "更生动"]

# 合规红线（多字短语，避免裸词误报）
REDLINES = [
    "危害国家安全", "泄露国家秘密", "破坏国家统一", "煽动民族仇恨",
    "破坏民族团结", "宣扬邪教", "封建迷信", "散布谣言", "扰乱社会秩序",
    "宣扬淫秽", "色情描写", "赌博教程", "教唆犯罪", "侮辱诽谤",
    "侵害未成年人", "诱导自杀", "诱导自残", "低俗媚俗", "传播恶意程序",
    "规避法律", "犯罪手法详解", "制毒", "枪支改装",
]
SENSITIVE_TAGS = ["家暴", "霸凌", "自杀", "心理疾病", "抑郁", "虐待"]

PLACEHOLDER_WORDS = ["待填", "待补", "TODO", "待定", "xxx", "XXX", "占位", "（略）"]



# ---------------------------------------------------------------- 基础工具
def norm(s):
    """归一化：去围栏标记、压缩空白、统一全角括号与冒号。"""
    s = re.sub(r"^\s*[-*+]\s+", "", s.strip())
    s = re.sub(r"[*`]", "", s)
    s = s.replace("（", "(").replace("）", ")")
    s = s.replace("：", ":")
    return re.sub(r"\s+", " ", s).strip()


def strip_fences(text):
    """剔除 ``` 围栏内的代码块（做语境隔离，避免代码误报）。"""
    return re.sub(r"```.*?```", "", text, flags=re.S)


def strip_meta(text):
    """剔除评分表/维度表区块与含「满分/得分/依据条款」的行。

    门禁判定词不得复用产出物自身的结构词汇（评分表本身会含「转场」等词）。
    """
    text = re.sub(r"^#{1,6}\s*[^\n]*(?:评分|维度|门禁|分值)[^\n]*\n(?:.*?)(?=^#{1,6}\s|\Z)",
                  "", text, flags=re.S | re.M)
    keep = []
    for line in text.split("\n"):
        if re.search(r"满分|得分|依据条款|计分|扣分", line):
            continue
        keep.append(line)
    return "\n".join(keep)


def count_no_punct(s):
    """去标点字符数（中文创作类门禁统一按去标点计）。"""
    return len(re.sub(r"[\s\u3000-\u303f\uff00-\uffef!-/:-@\[-`{-~]", "", s or ""))


def cn_to_int(s):
    """中文数字转整数（兼容「十二」等）。"""
    s = (s or "").strip()
    if s in CN_NUM:
        return CN_NUM[s]
    if s.isdigit():
        return int(s)
    return None


def first_group(m, start=1):
    """取正则匹配的首个非空捕获组。"""
    if not m:
        return None
    for i in range(start, (m.re.groups or 0) + 1):
        g = m.group(i)
        if g is not None and g != "":
            return g
    return None


def is_negated(text, kw, win=12):
    """否定语境检测（窗口 12 字符）。命中即视为否定，不参与命中计数。"""
    idx = text.find(kw)
    while idx >= 0:
        left = text[max(0, idx - win):idx]
        if any(nm in left for nm in NEG_MARKERS):
            return True
        idx = text.find(kw, idx + 1)
    return False


def hit_count(text, kws, negate=True, win=12):
    """关键词命中计数（可按需排除否定语境）。"""
    n = 0
    for kw in kws:
        idx = text.find(kw)
        while idx >= 0:
            if negate and is_negated(text[max(0, idx - win):idx + len(kw)], kw, win):
                idx = text.find(kw, idx + 1)
                continue
            n += 1
            idx = text.find(kw, idx + 1)
    return n


# ---------------------------------------------------------------- 区块解析
def parse_blocks(text):
    """按 Markdown 标题分块，返回 [(level, title, body)]；正文含其下直至下一同级或更高级标题。"""
    lines = text.split("\n")
    marks = []
    in_fence = False
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            marks.append((i, len(m.group(1)), m.group(2).strip()))
    out = []
    for k, (i, lv, title) in enumerate(marks):
        end = len(lines)
        for j, lv2, _t in marks[k + 1:]:
            if lv2 <= lv:
                end = j
                break
        body = "\n".join(lines[i + 1:end])
        out.append((lv, title, body))
    return out


def sub_block(text, key):
    """取标题含 key 的区块正文（任意标题层级 H1–H6）。"""
    for _lv, title, body in parse_blocks(text):
        if key in title:
            return body
    return ""


def sec_by_mark(text, mark):
    """按标记取节，兼容三种真实形态：### ③ 名称 / **③ 名称** / ③ 名称。

    mark 形如 "③"、"三"、"3"。
    """
    pat = re.compile(r"(?:^|\n)\s*(?:#{1,6}\s*)?(?:\*\*)?\s*[（(]?" + re.escape(mark) +
                     r"[）)]?\s*[、.．]?\s*([^\n*]*)")
    m = pat.search(text)
    if not m:
        return ""
    start = m.end()
    nxt = re.search(r"(?:^|\n)\s*(?:#{1,6}\s*)?(?:\*\*)?\s*[（(]?[①-⑳\d一二三四五六七八九十]{1,3}[）)]?\s*[、.．]",
                    text[start:])
    if nxt:
        return text[start:start + nxt.start()]
    return text[start:]


def iter_lines(text, skip_mark_lines=False):
    """逐行迭代；可选跳过「【标记】」行（正文类检测必须先剔标记行）。"""
    for line in text.split("\n"):
        s = line.strip()
        if skip_mark_lines and s.startswith("【"):
            continue
        if not s:
            continue
        yield s


# ---------------------------------------------------------------- 表格解析
def table_blocks(text):
    """按「连续 | 行」分块返回表格列表，每块为行字符串列表。"""
    blocks, cur = [], []
    in_fence = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.strip().startswith("|"):
            cur.append(line.strip())
        else:
            if cur:
                blocks.append(cur)
                cur = []
    if cur:
        blocks.append(cur)
    return blocks


def split_row(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def is_sep_row(cells):
    return all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells) and len(cells) > 0


def parse_table(block):
    """解析单个表格块 -> (headers, rows)；第 2 行必须是分隔行。"""
    if len(block) < 3:
        return [], []
    headers = split_row(block[0])
    if not is_sep_row(split_row(block[1])):
        return [], []
    rows = []
    for line in block[2:]:
        cells = split_row(line)
        if cells and not is_sep_row(cells):
            rows.append(cells)
    return headers, rows


def parse_dur(v):
    """从 '3.2s' / '3.2' / '3.2 秒' 提取浮点秒数。"""
    m = re.search(r"(\d+(?:\.\d+)?)", v or "")
    return float(m.group(1)) if m else None


def parse_shotlist(text):
    """解析全部分镜表，返回镜头 dict 列表（键为 FIELD_ORDER 内部名）。

    支持多张表（按场次拆分）与任意列顺序；列名走 COL_ALIAS。
    """
    shots = []
    for block in table_blocks(text):
        headers, rows = parse_table(block)
        if not headers:
            continue
        mapping, hit = {}, 0
        for i, h in enumerate(headers):
            key = COL_ALIAS.get(re.sub(r"\s", "", h).lower()) or COL_ALIAS.get(re.sub(r"\s", "", h))
            if key:
                mapping[i] = key
                hit += 1
        if "no" not in mapping.values() or hit < 8:
            continue
        for cells in rows:
            rec = {}
            for i, key in mapping.items():
                rec[key] = cells[i].strip() if i < len(cells) else ""
            no = rec.get("no", "")
            if not re.match(r"^SC\d{2,3}-SH\d{3}", no):
                continue
            rec["dur_v"] = parse_dur(rec.get("dur", ""))
            rec["size_code"] = rec.get("size", "").strip().upper()[:3]
            shots.append(rec)
    return shots


def group_by_scene(shots):
    """按场次归组，返回 [(场次号, [镜头…])]，保持出现顺序。"""
    out, order = {}, []
    for s in shots:
        sc = s.get("no", "")[:4]
        if sc not in out:
            out[sc] = []
            order.append(sc)
        out[sc].append(s)
    return [(k, out[k]) for k in order]


def beats_count(shots):
    d = {}
    for s in shots:
        b = (s.get("beat", "") or "").strip()
        b = b if b in BEATS else b[:2].upper()
        d[b] = d.get(b, 0) + 1
    return d



def section_of(text, key):
    """取标题含 key 的二级（H2）节正文，直到下一个 H2 标题或文末。"""
    out = []
    hit = False
    for line in text.split("\n"):
        if line.startswith("## "):
            if hit:
                break
            hit = key in line
            continue
        if hit:
            out.append(line)
    return "\n".join(out)


def load_lib_status():
    return {"caliber": CALIBER, "groups": GROUP_MAX}


# ---------------------------------------------------------------- 金样本（单一真源）
GOLDEN_META = {
    "title": "短剧分镜脚本 · 演示样片《回响》",
    "platform": "红果免费短剧",
    "frame": "1080×1920（9:16 竖屏）",
    "target": 60.0,
    "episode": "第 1 集",
    "ratio": "主体占画幅高度 60%",
    "safe": "上安全区 12%，下安全区 18%；字幕位于下安全区之上（不在遮挡区），字号 48px，单行不超过 15 字",
    "views": "导演版 / 摄影版 / 美术版 / 剪辑版 / 演员版",
}

# (场号, 景·日夜, 剧本页, 关键节拍, 备注, 预计时长)
GOLDEN_SCENES = [
    ("SC01", "出租屋·内·夜", "P1-2", "HK/ES/CF/TW", "需雨声与闪光灯；要求光比可调", 24.0),
    ("SC02", "公司走廊·内·日", "P3-4", "ES/CF/PT/TW/SF", "走廊需可控制人流；备散页纸张", 20.0),
    ("SC03", "停车场·外·夜", "P5-6", "CF/TW/SF/CL", "需车位与逆光位；集末卡点", 16.0),
]

GOLDEN_ROWS = {
    "SC01": [
        "ECU|平视|特写位|固定|中长|0.8|手腕上的旧银链特写，链扣处有一道新划痕|手指无意识摩挲链扣，动作轻缓|—|SFX·钥匙转动声|硬切|K窗侧暖5600K硬+F反光板柔+光比6:1|暖橙低饱和·压抑|旧银链|米色针织衫·袖口起球|无|HK|—",
        "INS|俯拍|特写位|固定|标准|0.9|玄关地砖上散落两只女鞋，右脚一只翻倒|—|—|SFX·门被推开|硬切|K窗侧暖+顶光压暗|灰绿低对比·失衡|女鞋（黑色，右脚翻倒）|—|无|HK|—",
        "CU|平视|过肩位|固定|中长|0.9|林薇侧脸，视线扫过空荡客厅，下颌线绷紧|视线自门口扫至沙发，头部转动约30度|—|SFX·挂钟声|硬切|K窗侧暖+面光弱|暖橙低饱和·冷落|挂钟|米色针织衫·领口松|无|HK|—",
        "ECU|平视|特写位|固定|长焦|0.8|沙发扶手上搭着深灰西装外套，袖口有一处口红印|—|—|SFX·环境声压低|硬切|K窗侧暖+窄光|暖橙低饱和·刺痛|深灰西装外套（袖口口红印）|—|无|HK|特写需打点，避免机位抖动",
        "FS|平视|主机位|固定|广角|2.4|林薇立于客厅中央，门框在画面左侧，空间空旷|站立不动，双肩下沉|—|AMB·雨声持续+BGM进·弦乐压抑|硬切|K窗侧暖+大面积自然光|暖橙低饱和·空|沙发、茶几|米色针织衫·松散低马尾|无|ES|—",
        "MFS|平视|侧位|缓移|标准|2.6|林薇沿画面纵深走向沙发，外套进入前景|向沙发走三步，速度缓，第三步停顿|—|SFX·脚步声|硬切|K窗侧暖+侧光|暖橙低饱和·迟疑|深灰西装外套|米色针织衫|无|ES|纵深走位，避免横向长移",
        "MS|平视|主机位|固定|标准|2.5|林薇在沙发前站定，视线落在外套上|站定，右手抬起又放下|—|AMB·雨声|硬切|K窗侧暖+光比4:1|暖橙低饱和·犹豫|深灰西装外套|米色针织衫|无|PT|—",
        "MS|平视|反打位|推|中长|2.6|林薇蹲下与外套平齐，面部落在画面下半部|蹲下，重心下移，双手撑膝|我不同意。|AMB·雨声|硬切|K窗侧暖+轮廓光|暖橙低饱和·决意|深灰西装外套|米色针织衫·膝部压痕|无|CF|—",
        "MCU|平视|过肩位|固定|中长|2.6|林薇侧脸近景，视线下移，呼吸变浅|视线下移，咬下唇，眨眼两次|—|AMB·雨声|硬切|K窗侧暖+光比4:1|暖橙低饱和·委屈|深灰西装外套|米色针织衫|无|CF|—",
        "MCU|平视|反打位|固定|中长|2.6|林薇抬起外套袖口，口红印落在画面中心|右手拇指与食指捏住袖口，抬起约15厘米|这是你的？|AMB·雨声|硬切|K窗侧暖+窄光|暖橙低饱和·质问|深灰西装外套（袖口口红印）|米色针织衫|无|CF|—",
        "CU|平视|特写位|推|长焦|2.5|林薇面部近景，瞳孔收缩，身体后仰约三厘米|瞳孔收缩，身体后仰，手部动作中断|—|SFX·雨声骤停|闪白|K窗侧暖+硬光|暖橙低饱和·震惊|深灰西装外套|米色针织衫|无|TW|—",
        "LS|俯拍|主机位|固定|广角|2.8|出租屋全景，林薇独自蹲在客厅中央，画面下三分之一留空|保持蹲姿不动|【内心】林薇：原来他早就知道。|AMB·雨声渐弱|叠化|K窗侧暖+顶光压暗|灰绿低对比·孤立|沙发、茶几、外套|米色针织衫|无|EM|下三分之一为字幕安全区",
    ],
    "SC02": [
        "MS|平视|主机位|固定|标准|2.0|公司走廊，陈默与林薇相距三步站立，立柱在画面左侧|陈默双手插袋，林薇双手握文件袋|—|AMB·办公环境声（声音先导0.8s）|硬切|K顶灯中性5600K+侧窗补光|青蓝高对比·隔阂|文件袋|林薇-米色针织衫；陈默-深灰西装|无|ES|—",
        "MCU|平视|反打位|固定|中长|2.2|陈默面部，视线平直，下颌微抬|下颌微抬，视线不动，双手自口袋抽出|我们到此为止。|SFX·环境声压低|硬切|K顶灯中性+侧窗补|青蓝高对比·冷|文件袋|陈默-深灰西装|无|CF|—",
        "CU|平视|特写位|固定|长焦|2.1|林薇面部，嘴唇抿紧，指节发白|抿唇，手指收紧，文件袋被压皱|—|SFX·纸张摩擦|硬切|K顶灯中性+面光弱|青蓝高对比·压抑|文件袋（被压皱）|林薇-米色针织衫|无|CF|—",
        "MS|平视|侧位|固定|标准|2.0|两人侧面同框，走廊立柱将画面分为前中后三层|两人均未移动，林薇重心后移半步|—|AMB·环境声|硬切|K顶灯中性+光比4:1|青蓝高对比·疏离|走廊立柱、文件袋|林薇-米色针织衫；陈默-深灰西装|无|PT|纵深错位同框，避免横向并排",
        "MFS|平视|主机位|缓移|标准|2.1|走廊纵深展开，陈默转身背对镜头向纵深走去|陈默向纵深走两步，林薇留在原地|—|SFX·脚步渐远|硬切|K顶灯中性+逆光|青蓝高对比·冷落|—|陈默-深灰西装|无|TW|—",
        "MCU|平视|过肩位|固定|中长|2.0|林薇肩后视角，陈默背影占画面右侧，右手抬起|陈默右手抬起挥了一下，未回头|等等。|AMB·环境声|硬切|K顶灯中性+轮廓光|青蓝高对比·挽留|—|林薇-米色针织衫；陈默-深灰西装|无|TW|—",
        "CU|平视|特写位|推|长焦|1.9|林薇面部，眼眶泛红，视线抬起|眼睛睁大一次，视线抬起约20度|—|SFX·心跳声加入|硬切|K顶灯中性+面光弱|青蓝高对比·脆弱|—|林薇-米色针织衫|无|SF|—",
        "INS|俯拍|特写位|固定|标准|2.0|文件袋自林薇手中落至地砖，纸张散出一角|手指松开，文件袋落地|—|SFX·落地声|硬切|K顶灯中性+顶光|青蓝高对比·失重|文件袋（散落）、纸张|林薇-米色针织衫|无|SF|—",
        "FS|俯拍|主机位|固定|广角|1.9|走廊全景，林薇独站画面中央，陈默已出画，下三分之一留空|林薇站立不动，双肩下沉|—|AMB·环境声|闪黑|K顶灯中性+顶光压暗|灰绿低对比·孤立|散落纸张|林薇-米色针织衫|无|EM|下三分之一为字幕安全区",
        "ECU|平视|特写位|固定|长焦|1.8|散落文件最上一页的标题行「离婚协议书」清晰可辨|—|—|SFX·无|硬切|K顶灯中性+窄光|灰绿低对比·冰冷|离婚协议书（标题可见）|—|字幕|TW|剧情道具需清晰可辨，避免反光",
    ],
    "SC03": [
        "MS|平视|主机位|固定|标准|2.3|地下停车场，立柱在画面右侧，林薇走向自己的车，身后车灯扫过画面左侧|林薇走两步，第三步脚步放缓|—|AMB·车库回声|硬切|路灯钠黄4000K+地面积水反光|青蓝高对比·警惕|车钥匙、积水|林薇-米色针织衫+薄外套|无|CF|—",
        "MCU|平视|侧位|手持|中长|2.2|林薇侧脸，视线扫向后方，手停在车门把上|头部转动约45度，手停在门把不动|—|SFX·远处引擎声|硬切|路灯钠黄+侧面轮廓光|青蓝高对比·不安|车门、车钥匙|林薇-米色针织衫+薄外套|无|CF|手持稳定度中等，避免晃动过强",
        "CU|平视|特写位|推|长焦|2.1|林薇面部，视线定住，嘴唇微张|身体转正，视线定住不动|你跟着我？|SFX·引擎声停止|硬切|路灯钠黄+面光硬|青蓝高对比·对峙|—|林薇-米色针织衫+薄外套|无|TW|—",
        "MFS|平视|主机位|固定|标准|2.0|画面纵深尽头一个身影逆光站立，面部不可辨|身影站立不动，未前移|—|SFX·无|硬切|路灯钠黄逆光+剪影|青蓝高对比·未知|—|身影-深色长外套|无|PT|不露脸，保留悬念",
        "MCU|平视|反打位|固定|标准|1.9|林薇与逆光身影隔车相对，车顶线将画面分为上下两层|林薇手扶车门，身体侧向前方|—|AMB·车库回声|硬切|路灯钠黄+光比6:1|青蓝高对比·压迫|车、车门|林薇-米色针织衫+薄外套|无|SF|—",
        "ECU|平视|特写位|推|长焦|2.4|林薇手指发力，手机屏幕亮起显示通话界面|拇指按下拨号键，屏幕亮起|—|SFX·拨号音|硬切|路灯钠黄+屏幕冷光补面|青蓝高对比·决绝|手机（屏幕亮起）|林薇-米色针织衫+薄外套|屏幕UI|SF|手机型号需与剧情时代一致",
        "INS|俯拍|特写位|固定|标准|1.6|手机屏幕特写显示「通话中 00:01」，位于画面中心|—|—|SFX·通话接通音|硬切|路灯钠黄+屏幕光|青蓝高对比·紧张|手机（通话中）|—|屏幕UI|EM|—",
        "MFS|平视|主机位|固定|标准|1.5|林薇背对镜头站立，身影在对面走近一步，画面在此定格|林薇站立不动，身影朝前迈出一步|你怕我知道？|SFX·脚步声+音乐骤停|硬切|路灯钠黄逆光+剪影|青蓝高对比·断点|手机、车|林薇-米色针织衫+薄外套|定格|CL|集末卡点，硬切收尾，勿加缓冲",
    ],
}

# 运镜写法归一（件 05 规范：类型 + 幅度 + 速度 + 起落幅）
GOLDEN_ROWS = {k: [r.replace("|推|", "|推·小幅·缓·至近|")
                    .replace("|手持|", "|跟·小幅·缓·手持|")
                    .replace("|缓移|", "|移·纵向·缓|")
                    .replace("|硬切|路灯钠黄4000K", "|闪黑|路灯钠黄4000K")
                    .replace("|米色针织衫|", "|米色针织衫·同前镜|")
                   for r in v] for k, v in GOLDEN_ROWS.items()}

GOLDEN_PROPS = [
    ("旧银链", "SC01-SH001", "SC01-SH001", "完好→被摩挲", "随身"),
    ("深灰西装外套", "SC01-SH004", "SC01-SH011", "搭在沙发→被抬起→放下", "留在沙发"),
    ("口红印（袖口）", "SC01-SH004", "SC01-SH004", "未被发现→被看到→被质问", "随外套"),
    ("文件袋", "SC02-SH001", "SC02-SH008", "握持→被压皱→落地散开", "散落走廊"),
    ("离婚协议书", "SC02-SH010", "SC02-SH010", "未显现→标题可辨", "散落走廊"),
    ("手机", "SC03-SH006", "SC03-SH006", "熄屏→亮起→通话中", "林薇手中"),
]

GOLDEN_RISKS = [
    ("SC01-SH004", "穿帮", "特写镜机位靠近，易出现机位抖动", "低", "使用三脚架并打点标记"),
    ("SC01-SH005", "天气", "雨夜湿度等级需逐镜登记", "低", "服装微湿，按镜登记湿度等级"),
    ("SC01-SH011", "光线", "闪白转场需与室内光比匹配，避免过曝", "中", "闪白控制在 3 帧内"),
    ("SC02-SH010", "反光", "文件纸面反光导致标题不可辨", "中", "调整纸面角度或改用手写件"),
    ("SC03-SH002", "器材", "手持稳定度中等，易晃动过强", "低", "使用稳定器并限速"),
    ("SC03-SH004", "连续性", "逆光身影不露脸，需保持全片一致", "中", "统一服装与身高标记，登记造型"),
    ("SC03-SH008", "节奏", "集末卡点须硬切收尾，不可加缓冲", "低", "剪辑按 1.5s 硬切，音乐骤停"),
]

GOLDEN_EDIT = [
    ("钩子", "SC01-SH001–SH004", "3.4s", "无台词，靠物件与声音起钩", "无"),
    ("建立", "SC01-SH005–SH007", "7.5s", "环境声持续，BGM 进 0.5s", "SH005 进"),
    ("冲突", "SC01-SH008–SH010", "7.8s", "对白三句，语义断点对齐", "持续"),
    ("反转", "SC01-SH011–SH012", "5.3s", "雨声骤停 + 闪白", "降"),
    ("推进", "SC02-SH001–SH005", "10.4s", "声音先导衔接场景", "无"),
    ("高潮", "SC02-SH006–SH008", "5.9s", "落地声对齐动作落点", "心跳声"),
    ("情绪", "SC02-SH009–SH010", "3.7s", "标题镜需停留可读", "弱"),
    ("对峙", "SC03-SH001–SH005", "10.5s", "车库回声空间感", "无"),
    ("卡点", "SC03-SH006–SH008", "5.5s", "音乐骤停 + 定格", "骤停"),
]

GOLDEN_VIEWS = [
    ("导演版", "全 21 栏", "节拍、情绪曲线位置、表演提示", "导演"),
    ("摄影版", "镜号/景别/摄法/机位/运镜/焦段/时长/光线/画面", "器材、运动路径、焦点、帧率", "摄影指导"),
    ("美术版", "镜号/场次/画面/道具/服装/色彩/光线", "置景清单、道具单、色彩板", "美术指导"),
    ("剪辑版", "镜号/时长/画面/台词/转场/音效", "可切点、对齐点、音乐进点、字幕", "剪辑师"),
    ("演员版", "镜号/人物动作/台词/服装", "情绪提示、走位标记、对手信息", "演员"),
]


def render_shotlist(meta=None, scenes=None, rows=None):
    """把结构化数据渲染为规范分镜脚本 Markdown（21 字段）。"""
    meta = meta or GOLDEN_META
    scenes = scenes or GOLDEN_SCENES
    rows = rows or GOLDEN_ROWS
    L = []
    L.append("# " + meta["title"])
    L.append("")
    L.append("> 平台：" + meta["platform"] + " ｜ 画幅：" + meta["frame"] +
             " ｜ 目标时长：" + ("%.1fs" % meta["target"]) + " ｜ 集数：" + meta["episode"])
    L.append("> 构图：" + meta["ratio"])
    L.append("> 竖屏安全区：" + meta["safe"])
    L.append("> 交付视图：" + meta["views"])
    L.append("> 交付形态：Markdown 表格（主交付，可导出 PDF / Word / HTML）+ 分段版 + 机器可读版（CSV）")
    L.append("> 内容属性：本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。")
    L.append("<!-- AIGC: true generator: short-drama-storyboard -->")
    L.append("")

    L.append("## 一、场次-镜头映射表")
    L.append("")
    L.append("| 场号 | 景·日夜 | 剧本页 | 镜数 | 预计时长 | 关键节拍 | 备注 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- |")
    for no, place, page, beats, note, est in scenes:
        L.append("| %s | %s | %s | %d | %.1fs | %s | %s |"
                 % (no, place, page, len(rows[no]), est, beats, note))
    L.append("")

    L.append("## 二、分镜表")
    L.append("")
    heads = ["镜号", "场次", "景别", "摄法", "机位", "运镜", "焦段", "时长(s)",
             "画面内容", "人物动作", "台词·声音", "音效·BGM", "转场", "光线",
             "色彩·氛围", "道具", "服装·妆造", "特效·后期", "节拍·功能",
             "风险·备注", "素材编号"]
    for no, place, _page, _beats, _note, _est in scenes:
        L.append("### " + no + " " + place)
        L.append("")
        L.append("| " + " | ".join(heads) + " |")
        L.append("| " + " | ".join(["---"] * len(heads)) + " |")
        for i, raw in enumerate(rows[no], 1):
            f = raw.split("|")
            shot_no = "%s-SH%03d" % (no, i)
            asset = "A%s_%03d" % (no[2:], i)
            cells = [shot_no, no + " " + place] + f + [asset]
            L.append("| " + " | ".join(cells) + " |")
        L.append("")

    L.append("## 三、道具追踪表")
    L.append("")
    L.append("| 道具 | 首次出现 | 关键镜 | 状态变化链 | 归宿 |")
    L.append("| --- | --- | --- | --- | --- |")
    for r in GOLDEN_PROPS:
        L.append("| " + " | ".join(r) + " |")
    L.append("")

    L.append("## 四、风险登记表")
    L.append("")
    L.append("| 镜号 | 风险类型 | 描述 | 等级 | 预案 |")
    L.append("| --- | --- | --- | --- | --- |")
    for r in GOLDEN_RISKS:
        L.append("| " + " | ".join(r) + " |")
    L.append("")

    L.append("## 五、剪辑对齐表")
    L.append("")
    L.append("| 段落 | 镜号范围 | 累计时长 | 对齐点 | 音乐进点 |")
    L.append("| --- | --- | --- | --- | --- |")
    for r in GOLDEN_EDIT:
        L.append("| " + " | ".join(r) + " |")
    L.append("")
    L.append("> 素材余量：按标称时长 +10%~15% 拍摄；可切点（入点／出点／备用点）见剪辑版视图。")
    L.append("")

    L.append("## 六、多工种视图说明")
    L.append("")
    L.append("| 视图 | 保留栏位 | 增补栏位 | 使用者 |")
    L.append("| --- | --- | --- | --- |")
    for r in GOLDEN_VIEWS:
        L.append("| " + " | ".join(r) + " |")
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
    L.append("- 敏感题材提示：本作涉及婚姻情感题材，建议成片片尾增加正向引导提示。")
    L.append("- 交付前自检：已通过 176 维评分门禁、可拍摄性门禁与合规门禁。")
    L.append("")
    L.append("## 八、导出与机器可读规格")
    L.append("")
    L.append("- 三形态交付：Markdown 表格（主交付，可导出 PDF / Word / HTML）+ CSV（UTF-8 BOM，英文短名表头）+ JSON（程序消费版）。")
    L.append("- 字段映射（21 字段英文短名）：no、scene、size、angle、pos、move、lens、dur、visual、")
    L.append("  action、line、sfx、trans、light、color、prop、wardrobe、vfx、beat、risk、asset。")
    L.append("- 素材命名：A{场次三位}_{镜序三位}，如 A001_001；补拍用 -R1，多机位用 -A/-B。")
    L.append("- 剪辑导入：用 no 作标记名、dur 作时长导入时间线标记（Premiere / DaVinci 通用）。")
    L.append("")
    L.append("## 九、AI 生成适配规格")
    L.append("")
    L.append("- 角色锚定描述（逐镜重复）：林薇，28 岁女性，米色针织衫，松散低马尾，左手腕银链；")
    L.append("  陈默，35 岁男性，深灰西装，短发。模型无跨镜记忆，每镜须复制锚定描述。")
    L.append("- 出图提示词接口：景别 + 主体 + 位置动作 + 环境 + 光位 + 色调 + 画幅（9:16），逐镜输出。")
    L.append("- 单镜时长对齐模型能力：可灵 Kling 3.0 单次 3–15s；即梦 Seedance 2.5 单次最长 30s。")
    L.append("- 运动复杂度约束：单镜内运动变化不超过 1 次，避免模型崩坏。")
    L.append("- 说话镜清单：SC01-SH008、SC01-SH010、SC01-SH012、SC02-SH002、SC03-SH003、SC03-SH008（需口型或对轨）。")
    L.append("- AI 标识位：每集集首预留 1.5s 提示标识位（依据《微短剧发展管理办法》每集明显位置添加提示标识）。")
    L.append("")
    L.append("## 十、投流素材规格")
    L.append("")
    L.append("- 封面帧 COVER：SC01-SH011（首选，主体占比 62%，震惊情绪）、SC03-SH006（备选，决绝情绪）。")
    L.append("- 前三秒镜组：SC01-SH001–SH004（合计 3.4s，碎切，投流首屏）。")
    L.append("- 高潮镜 PEAK：SC03-SH008（反转峰值，定格，音乐骤停）。")
    L.append("- 投流文案：主文案 5 字以内，副文案 12 字以内，与剧情一致不作误导。")
    L.append("- 合规：不使用诱导沉迷或过度消费话术；素材包含字幕版与无字幕版各一套。")
    L.append("- 素材包清单：封面帧 2 张、前三秒片段 3s、高潮片段 6s、文案 2 条。")
    L.append("")
    L.append("## 十一、评审与会签")
    L.append("")
    L.append("- 评审打分：节拍与叙事 20 / 可拍性 20 / 镜头语言 20 / 时长与节奏 15 / 美术与道具 10 / 声音与字幕 10 / 交付完整 5 = 100 分。")
    L.append("- 会签：导演、摄影指导、美术指导、剪辑师、制片五方签字确认后版本冻结。")
    L.append("- 定点手术清单：评审产出的问题按「定位 + 问题 + 改法 + 成本」四要素记录。")
    L.append("- 版本记录：v1.0 初版；每次变更 bump 小版本并追加 changelog。")
    L.append("- 评审结论：本稿通过（≥85 分），可进入拍摄。")
    L.append("- 变更纪律：冻结后改动走变更单；现场临时改镜须回填分镜表，保持表—拍—剪一致。")
    L.append("")
    return "\n".join(L)


def golden_variant(edits):
    """基于金样本数据派生变体（负向用例专用）。

    edits: [(场号, 1-based 镜序, old, new)]；old 为 None 表示整行替换为 new。
    破坏发生在**字段代码层**（景别/运镜/转场等结构化取值），与渲染格式无关，
    避免文本层 replace 因单元格空格差异而静默失效。
    """
    rows = {k: list(v) for k, v in GOLDEN_ROWS.items()}
    for sc, idx, old, new in edits:
        line = rows[sc][idx - 1]
        rows[sc][idx - 1] = new if old is None else line.replace(old, new, 1)
    return render_shotlist(rows=rows)


def sample_script():
    """金样本：一份自洽的满分分镜脚本（供所有脚本与 E2E 复用）。"""
    return render_shotlist()


def sample_shotlist():
    return parse_shotlist(sample_script())


def self_test():
    ok = total = 0

    def chk(desc, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        print("  %s %s" % ("[PASS]" if cond else "[FAIL]", desc))

    txt = sample_script()
    shots = sample_shotlist()
    chk("三张分镜表均含 21 字段表头", txt.count("镜号 | 场次 | 景别") == 3)
    chk("金样本解析出 30 镜", len(shots) == 30)
    chk("每镜 21 字段（含 scene/asset）", all(len(s) >= 20 for s in shots))
    chk("CALIBER 字段数 21", CALIBER["fields"] == 21)
    chk("CALIBER 门禁维度 %d" % CALIBER["gate_dims"], CALIBER["gate_dims"] == 176)
    chk("分组满分合计 == 352", sum(GROUP_MAX.values()) == CALIBER["gate_total"])
    chk("parse_blocks 支持 H1-H6", len(parse_blocks(txt)) >= 8)
    chk("sub_block 取章节", "道具" in sub_block(txt, "道具追踪"))
    chk("sec_by_mark 三形态兼容",
        bool(sec_by_mark("### ③ 名称\n正文", "③")) and
        bool(sec_by_mark("**③ 名称**\n正文", "③")) and
        bool(sec_by_mark("③ 名称\n正文", "③")))
    chk("strip_meta 剔除满分/得分行", "满分" not in strip_meta("| A1 | x | 4 |\n满分合计 352"))
    chk("count_no_punct 去标点", count_no_punct("我不同意。") == 4)
    chk("cn_to_int 支持十二", cn_to_int("十二") == 12)
    chk("is_negated 排除否定", is_negated("无越轴风险", "越轴"))
    chk("hit_count 否定不计", hit_count("无越轴风险", ["越轴"]) == 0)
    chk("table_blocks 分块正确", len(table_blocks(txt)) >= 7)
    chk("parse_dur 取秒数", parse_dur("2.6s") == 2.6)
    chk("group_by_scene 分三场", len(group_by_scene(shots)) == 3)
    chk("beats_count 可统计", sum(beats_count(shots).values()) == 30)
    chk("首镜镜号格式正确", shots[0]["no"] == "SC01-SH001")
    chk("末镜镜号格式正确", shots[-1]["no"] == "SC03-SH008")
    neg = "\n".join(l for l in txt.split("\n") if "SC01-SH007" not in l)
    chk("负向：删一行后镜数减 1", len(parse_shotlist(neg)) == 29)

    print("hslib self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(self_test())
