#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""短剧分镜脚本 128 维评分门禁（352 分制，门禁线 92%）。

出厂门禁：得分率 ≥92% 交付；80–91% 定向迭代；60–79% 局部重做；<60% 回炉。
维度分值表权威副本：references/16-shotlist-128-dimension-gate.md（本脚本直接解析比对）。

用法：
  python shotlist_score.py --input 分镜脚本.md
  python shotlist_score.py --align-doc        # 脚本内分值表 ↔ 文档双向对齐
  python shotlist_score.py --self-test
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

DOC_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "references", "16-shotlist-128-dimension-gate.md")

# 覆盖 4 组的行动词（动作描述须含动词或位移）
VERBS = ("走", "跑", "站", "坐", "蹲", "抬", "放", "推", "拉", "握", "松", "转", "点",
         "按", "捏", "扣", "睁", "闭", "咬", "抿", "看", "扫", "移", "停", "落", "起",
         "撑", "靠", "退", "逼", "伸", "缩", "抖", "砸", "撕", "挥", "迈", "跨", "抵",
         "摩挲", "收紧", "压皱", "松开", "转动", "扶", "侧向", "插", "抽出", "眨眼",
         "定住", "前移", "拔", "拨", "压", "扯", "拽", "勾", "托", "拎", "举")
MAG_WORDS = ("约", "半", "步", "厘米", "度", "米", "次", "小幅", "中幅", "大幅",
             "缓", "快", "急", "慢", "轻缓", "匀速", "下沉", "下移", "上移", "放下",
             "抬起", "后仰", "下压", "收紧", "松开", "不动", "停住", "转身", "半步")
BODY_SIGNALS = ("手指", "指节", "手", "肩", "唇", "视线", "眉", "下颌", "呼吸",
                "瞳孔", "眼", "额头", "重心", "身体", "膝盖", "拇指", "背")
EMO_WORDS = ("压抑", "委屈", "震惊", "决意", "脆弱", "决绝", "对峙", "不安",
             "愤怒", "羞辱", "崩溃", "刺痛")
PSYCH_WORDS = ("心里", "内心感到", "心里想", "十分", "非常", "复杂", "失落",
               "痛苦", "难过", "悲伤", "激动", "感觉", "仿佛", "似曾")
UNFILMABLE = ("氛围感", "科技感", "高级感", "意境", "唯美", "高级", "气质",
              "用心感受", "充满张力", "耐人寻味")
BOOK_LANG = ("因此", "然而", "综上所述", "总而言之", "首先其次", "换言之",
             "与此同时", "不可否认", "毋庸置疑")
SUMMARY_LINE = ("正如我所料", "果然如此", "这就是", "这就是所谓的", "一切早有")
SPATIAL = ("FS", "MFS", "LS", "ELS")
HOOK_SIZES = ("CU", "ECU", "INS")
SPEED = hslib.CALIBER["speed"]


def _g(cap, cond, label, miss):
    return (cap, label) if cond else (0, miss)


def build_ctx(text):
    shots = hslib.parse_shotlist(text)
    headers = []
    for block in hslib.table_blocks(text):
        cells = hslib.split_row(block[0])
        if "镜号" in cells:
            headers = cells
            break
    scenes = hslib.group_by_scene(shots)
    totals = {}
    for sc, ss in scenes:
        totals[sc] = sum(x.get("dur_v") or 0 for x in ss)
    declared, scene_est = {}, {}
    for line in text.split("\n"):
        if not line.strip().startswith("|"):
            continue
        cells = hslib.split_row(line)
        if len(cells) >= 5 and re.fullmatch(r"SC\d{2,3}", cells[0]):
            m1 = re.search(r"(\d+)", cells[3])
            if m1:
                declared[cells[0]] = int(m1.group(1))
            m2 = re.search(r"([0-9.]+)\s*s", cells[4])
            if m2:
                scene_est[cells[0]] = float(m2.group(1))
    mt = re.search(r"目标时长[:：]\s*([0-9.]+)\s*s", text)
    return {"text": text, "shots": shots, "headers": headers,
            "scenes": scenes, "scene_totals": totals,
            "declared": declared, "scene_est": scene_est,
            "target": float(mt.group(1)) if mt else None,
            "body": hslib.strip_fences(text)}


def _n(s, key):
    return (s.get(key, "") or "").strip()


def _is_blank(s, key):
    v = _n(s, key)
    return v in ("", "—", "-", "无", "/")


# ================================================================ A 表头规范（32）
def group_A(c):
    o, H, shots = {}, c["headers"], c["shots"]
    o["A1"] = _g(4, set(hslib.FIELD_CN.values()) <= set(H), "21 字段齐全",
                 "表头缺字段：%s" % sorted(set(hslib.FIELD_CN.values()) - set(H))[:4])
    o["A2"] = _g(2, len(H) >= 21, "三行表头结构", "表头列数 %d < 21" % len(H))
    o["A3"] = _g(2, bool(H) and H[0] == "镜号", "镜号为首列", "首列非镜号")
    txt = c["text"]
    bad_visual = [s["no"] for s in shots if any(w in _n(s, "visual") for w in UNFILMABLE)]
    o["A4"] = _g(4, not bad_visual, "画面内容可拍", "含不可拍表述：%s" % bad_visual[:3])
    psych = [s["no"] for s in shots if any(w in _n(s, "visual") for w in PSYCH_WORDS)]
    o["A5"] = _g(4, not psych, "无心理描写", "含心理描写：%s" % psych[:3])
    o["A6"] = _g(2, any(("(s)" in h or "秒" in h) for h in H),
                 "时长单位标注", "表头未声明时长单位")
    bad_scene = [s["no"] for s in shots
                 if not re.search(r"(内|外).*(日|夜)|(日|夜).*(内|外)|外景|内景", _n(s, "scene"))]
    o["A7"] = _g(2, not bad_scene, "场次格式统一", "场次缺内外/日夜：%s" % bad_scene[:3])
    o["A8"] = _g(2, "节拍·功能" in H or "节拍" in H, "节拍栏存在", "无节拍栏")
    o["A9"] = _g(2, any("风险" in h or "备注" in h for h in H), "风险栏存在", "无风险栏")
    o["A10"] = _g(2, ("CSV" in txt or "机器可读" in txt or "导出" in txt),
                  "机器可读版说明", "未说明机器可读交付")
    miss_req = [s["no"] for s in shots if any(not _n(s, k) for k in
                                              ("scene", "size", "angle", "pos", "move",
                                               "dur", "visual", "action", "trans", "prop", "beat"))]
    o["A11"] = _g(4, not miss_req, "必填项无空缺", "必填空缺：%s" % miss_req[:3])
    cols = set()
    for block in hslib.table_blocks(txt):
        head = hslib.split_row(block[0])
        _, rows = hslib.parse_table(block)
        if rows and head and head[0] == "镜号" and len(head) >= 15:
            cols.add(len(head))
    o["A12"] = _g(2, len(cols) <= 1, "Markdown 表格合法",
                  "分镜表列数不一致：%s" % sorted(cols))
    return o


# ================================================================ B 镜号编排（30）
def group_B(c):
    o, shots = {}, c["shots"]
    scenes = c["scenes"]
    gaps, seq_bad = [], []
    for sc, ss in scenes:
        nums = [int(re.search(r"SH(\d{3})", s["no"]).group(1)) for s in ss
                if re.search(r"SH(\d{3})", s["no"])]
        if nums:
            if [n for n in range(min(nums), max(nums) + 1) if n not in nums]:
                gaps.append(sc)
            if sorted(nums) != nums:
                seq_bad.append(sc)
    o["B1"] = _g(4, not gaps, "镜号连续", "跳号：%s" % gaps)
    nos = [s["no"] for s in shots]
    o["B2"] = _g(4, len(nos) == len(set(nos)), "无重号",
                 "重号 %d 个" % (len(nos) - len(set(nos))))
    o["B3"] = _g(2, all(re.match(r"^SC\d{2,3}-SH\d{3}", n) for n in nos),
                 "三段式编号", "存在非三段式镜号")
    multi = {}
    for s in shots:
        multi.setdefault(s["no"][:4], set()).add(_n(s, "scene").split(" ")[0])
    cross = [k for k, v in multi.items() if len(v) > 1]
    o["B4"] = _g(2, not cross, "场次归属唯一", "跨场归属：%s" % cross)
    suff = [n for n in nos if re.search(r"-[A-Z]\d?$", n)]
    o["B5"] = _g(2, all(re.match(r"^SC\d{2,3}-SH\d{3}-[A-Z]\d?$", n) for n in suff)
                 if suff else True, "补拍/多机位后缀规范", "后缀格式异常")
    decl = c.get("declared") or {}
    o["B6"] = _g(4, bool(decl), "映射表存在", "缺场次-镜头映射表")
    if decl:
        mism = [k for k, v in decl.items() if v != len(dict(scenes).get(k, []))]
        o["B7"] = _g(4, not mism, "映射表覆盖 100%", "镜数不符：%s" % mism)
    else:
        o["B7"] = (0, "无映射表")
    multi_info = [s["no"] for s in shots
                  if re.search(r"并且|同时|然后|之后又", _n(s, "visual"))]
    o["B8"] = _g(4, len(multi_info) * 4 <= len(shots), "一镜一义",
                 "多信息点镜：%s" % multi_info[:3])
    tiny = [s["no"] for s in shots if (s.get("dur_v") or 0) < hslib.CALIBER["shot_min"]]
    o["B9"] = _g(2, not tiny, "无碎镜", "过短镜：%s" % tiny[:3])
    o["B10"] = _g(2, len(shots) >= hslib.CALIBER["hook_shots"], "钩子段镜数达标",
                  "总镜数不足 %d" % hslib.CALIBER["hook_shots"])
    return o


# ================================================================ C 景别机位（38）
def group_C(c):
    o, shots = {}, c["shots"]
    codes = [_n(s, "size").upper() for s in shots]
    o["C1"] = _g(4, all(x in hslib.SHOT_SIZES for x in codes), "景别九级体系",
                 "越界景别：%s" % [x for x in codes if x not in hslib.SHOT_SIZES][:3])
    gr = {"close": 0, "mid": 0, "wide": 0, "far": 0}
    for x in codes:
        g = hslib.SIZE_GROUP.get(x)
        if g:
            gr[g] += 1
    n = max(1, len(codes))
    bad = [k for k, (lo, hi) in hslib.CALIBER["size_ratio"].items()
           if not (lo - 1e-9 <= gr[k] / n <= hi + 1e-9)]
    o["C2"] = _g(4, not bad, "景别配比合规",
                 "越界组：%s" % {k: round(gr[k] / n * 100, 1) for k in bad})
    jump, prev, pb = [], None, None
    for s in shots:
        code = _n(s, "size").upper()
        if code == "INS" or code not in hslib.SIZE_ORDER:
            continue
        i = hslib.SIZE_ORDER.index(code)
        b = _n(s, "beat")[:2].upper()
        if prev is not None and b == pb and abs(i - prev) > 2:
            jump.append(s["no"])
        prev, pb = i, b
    o["C3"] = _g(4, not jump, "无景别跳级", "跳级：%s" % jump[:3])
    tw_sf = [s for s in shots if _n(s, "beat")[:2].upper() in ("TW", "SF")]
    close_in = [s for s in tw_sf if _n(s, "size").upper() in HOOK_SIZES]
    o["C4"] = _g(4, (not tw_sf) or len(close_in) / len(tw_sf) >= 0.5,
                 "景别递进与情绪一致",
                 "反转/爽点段特写占比 %.0f%% < 50%%" %
                 (len(close_in) / len(tw_sf) * 100 if tw_sf else 0))
    rev = [i for i, s in enumerate(shots) if "反打位" in _n(s, "pos")]
    bal_ok = True
    for i in rev:
        for j in (i - 1, i + 1):
            if 0 <= j < len(shots) and "反打位" not in _n(shots[j], "pos"):
                a, b = _n(shots[i], "size").upper(), _n(shots[j], "size").upper()
                if a in hslib.SIZE_ORDER and b in hslib.SIZE_ORDER:
                    if abs(hslib.SIZE_ORDER.index(a) - hslib.SIZE_ORDER.index(b)) > 2:
                        bal_ok = False
                break
    o["C5"] = _g(2, bal_ok, "反打景别配平", "反打景别不配平")
    pos = [_n(s, "pos") for s in shots]
    badp = [s["no"] for s, p in zip(shots, pos)
            if p and not any(x in p for x in hslib.POSITIONS)]
    o["C6"] = _g(4, not badp, "机位六类体系", "越界机位：%s" % badp[:3])
    axis_bad = []
    for i in rev:
        near = shots[max(0, i - 2):i] + shots[i + 1:i + 3]
        if not any(any(h in _n(x, "pos") for h in ("主机位", "过肩位", "侧位")) for x in near):
            if not any(k in _n(shots[i], "risk") for k in ("越轴", "穿轴", "中性镜", "轴线")):
                axis_bad.append(shots[i]["no"])
    o["C7"] = _g(4, not axis_bad, "轴线单侧或已标注", "反打无承接：%s" % axis_bad[:3])
    eye_bad = [s["no"] for s in shots
               if "反打位" in _n(s, "pos") and "平视" not in _n(s, "angle")
               and "过肩" not in _n(s, "angle")]
    o["C8"] = _g(4, not eye_bad, "视线匹配（反打朝向一致）", "反打角度异常：%s" % eye_bad[:3])
    idx = [i for i, s in enumerate(shots) if _n(s, "size").upper() in SPATIAL]
    gap_bad, last = [], -1
    for i in range(len(shots)):
        if i in idx:
            last = i
        elif i - last >= 6:
            gap_bad.append(shots[i]["no"])
            last = i
    o["C9"] = _g(2, not gap_bad, "空间重申镜间隔合规", "缺空间重申：%s" % gap_bad[:3])
    tilt_bad = [s["no"] for s in shots
                if ("仰拍" in _n(s, "angle"))
                and _n(s, "beat")[:2].upper() not in ("CF", "TW", "SF", "HK")]
    o["C10"] = _g(2, not tilt_bad, "角度语义一致", "仰拍语义不符：%s" % tilt_bad[:3])
    bad_ang = [s["no"] for s in shots
               if _n(s, "angle") and not any(a in _n(s, "angle") for a in hslib.ANGLES)]
    o["C11"] = _g(2, not bad_ang, "摄法栏规范", "越界摄法：%s" % bad_ang[:3])
    indoor = set()
    for _sc, ss in c["scenes"]:
        for s in ss:
            if "内" in _n(s, "scene"):
                indoor.add(s["no"])
    bad_compat = [s["no"] for s in shots
                  if s["no"] in indoor and "环绕" in _n(s, "move")
                  and "小空间" not in _n(s, "risk")]
    o["C12"] = _g(2, not bad_compat, "机位与场地相容", "小空间环绕：%s" % bad_compat[:3])
    return o


# ================================================================ D 运镜（22）
def group_D(c):
    o, shots = {}, c["shots"]
    moves = [_n(s, "move") for s in shots]
    heads = [re.split(r"[·\s]", m)[0] for m in moves]
    bad_mv = [m for m, h in zip(moves, heads) if not any(h.startswith(x) for x in hslib.MOVES)]
    o["D1"] = _g(2, not bad_mv, "运镜十种体系", "越界运镜：%s" % bad_mv[:3])
    mv_idx = [i for i, h in enumerate(heads) if h != "固定"]
    o["D2"] = _g(2, all(re.search(r"(小|中|大)幅|纵向|横向|([0-9.]+)\s*(度|米|m|°)", moves[i])
                 for i in mv_idx), "运镜含幅度", "缺幅度")
    o["D3"] = _g(2, all(re.search(r"缓|快|匀速|急|慢", moves[i]) for i in mv_idx),
                 "运镜含速度", "缺速度")
    o["D4"] = _g(2, all(re.search(r"至|到|终点|落幅|跟|平行|纵向|横向", moves[i]) for i in mv_idx)
                 if mv_idx else True, "运镜含起落幅", "缺起落幅")
    bad_mot = [shots[i]["no"] for i in mv_idx
               if _n(shots[i], "beat")[:2].upper() not in ("CF", "TW", "SF", "EM", "HK", "CL")]
    o["D5"] = _g(4, len(bad_mot) * 3 <= len(shots), "运镜有戏剧动机",
                 "运动镜动机不明：%s" % bad_mot[:3])
    o["D6"] = _g(4, len(mv_idx) <= len(shots) * 0.6, "无无理由全程运动",
                 "运动镜占 %.0f%% > 60%%" % (len(mv_idx) / max(1, len(shots)) * 100))
    conflict = []
    for i in range(1, len(heads)):
        if {heads[i - 1], heads[i]} == {"推", "拉"}:
            conflict.append(shots[i]["no"])
    o["D7"] = _g(2, not conflict, "运动镜相接不冲突", "推拉直连：%s" % conflict[:3])
    lat = [s["no"] for s in shots
           if "移" in _n(s, "move") and re.search(r"横向|横移|左右", _n(s, "move"))
           and not re.search(r"纵深|竖向|纵向", _n(s, "move") + _n(s, "risk") + _n(s, "visual"))]
    o["D8"] = _g(2, not lat, "竖屏运动限制", "大幅横移：%s" % lat[:3])
    zoom = [s["no"] for s in shots if "变焦" in _n(s, "move")]
    o["D9"] = _g(1, all("变焦" in _n(s, "move") for s in shots if s["no"] in zoom),
                 "变焦标注区分", "变焦标注异常")
    o["D10"] = _g(1, all(_n(s, "lens") for s in shots), "焦段栏填写", "焦段栏空缺")
    return o


# ================================================================ E 时长（32）
def group_E(c):
    o, shots = {}, c["shots"]
    durs = [s.get("dur_v") or 0 for s in shots]
    o["E1"] = _g(4, all(re.search(r"\d+\.\d", _n(s, "dur")) for s in shots),
                 "时长精确到 0.1s", "存在非一位小数时长")
    o["E2"] = _g(4, all(d <= hslib.CALIBER["shot_max"] + 1e-9 for d in durs),
                 "单镜 ≤4.0s", "超上限镜存在")
    o["E3"] = _g(2, all(d >= hslib.CALIBER["shot_min"] - 1e-9 for d in durs),
                 "单镜 ≥0.5s", "低于下限镜存在")
    bad_scene = []
    for sc, est in (c.get("scene_est") or {}).items():
        t = c["scene_totals"].get(sc, 0)
        if abs(t - est) / est > hslib.CALIBER["scene_tol"]:
            bad_scene.append(sc)
    o["E4"] = _g(4, not bad_scene, "单场合计收敛", "偏差超限：%s" % bad_scene)
    total, target = sum(durs), c.get("target")
    if target:
        o["E5"] = _g(4, abs(total - target) / target <= hslib.CALIBER["total_tol"],
                     "全集合计收敛",
                     "%.1fs vs %.1fs 偏差 %.1f%%" % (total, target, abs(total - target) / target * 100))
    else:
        o["E5"] = (0, "未声明目标时长")
    over = []
    for s in shots:
        ln = _n(s, "line")
        if ln and ln not in ("—", "-", "无"):
            t = ln.split("：")[-1] if "：" in ln else (ln.split(":")[-1] if ":" in ln else ln)
            need = hslib.count_no_punct(t) / SPEED
            if need > (s.get("dur_v") or 0) * hslib.CALIBER["line_slack"]:
                over.append(s["no"])
    o["E6"] = _g(4, not over, "台词无超时", "超时镜：%s" % over[:3])
    n = max(1, len(durs))
    avg = total / n
    o["E7"] = _g(2, hslib.CALIBER["avg_min"] <= avg <= hslib.CALIBER["avg_max"],
                 "平均镜长合规", "平均 %.2fs 越界" % avg)
    hook = sum(durs[:hslib.CALIBER["hook_shots"]])
    o["E8"] = _g(4, hook <= hslib.CALIBER["hook_max"] + 1e-9, "钩子段时长合规",
                 "钩子段 %.1fs > %.1fs" % (hook, hslib.CALIBER["hook_max"]))
    cl = [s for s in shots if _n(s, "beat")[:2].upper() == "CL"]
    o["E9"] = _g(2, (not cl) or all(0.8 <= (s.get("dur_v") or 0) <= 1.6 for s in cl),
                 "卡点段时长合规", "卡点镜时长越界")
    base = {"ELS": 2.8, "LS": 2.8, "FS": 2.0, "MFS": 1.8, "MS": 1.6,
            "MCU": 1.3, "CU": 1.1, "ECU": 0.9, "INS": 0.8}
    off = [s["no"] for s in shots
           if _n(s, "size").upper() in base
           and abs((s.get("dur_v") or 0) - base[_n(s, "size").upper()]) > 1.0]
    o["E10"] = _g(2, len(off) * 5 <= len(shots), "时长基准匹配",
                  "偏离基准：%s" % off[:3])
    return o


# ================================================================ F 转场剪辑（20）
def group_F(c):
    o, shots = {}, c["shots"]
    o["F1"] = _g(4, all(_n(s, "trans") for s in shots), "每镜转场已填", "转场栏空缺")
    bad = [s["no"] for s in shots
           if _n(s, "trans") and not any(t in _n(s, "trans") for t in hslib.TRANSITIONS)]
    o["F2"] = _g(2, not bad, "转场取自体系", "越界转场：%s" % bad[:3])
    soft = ("闪黑", "叠化", "匹配剪", "遮挡转场", "甩接")
    jump = []
    firsts = []
    for _sc, ss in c["scenes"]:
        firsts.append(ss[0])
    for s in firsts[1:]:
        if not any(k in _n(s, "trans") for k in soft) and "声音先导" not in _n(s, "sfx"):
            jump.append(s["no"])
    o["F3"] = _g(4, not jump, "跨场转场有依据", "跨时空裸硬切：%s" % jump[:3])
    o["F4"] = _g(2, sum(1 for s in shots if "叠化" in _n(s, "trans")) <= 1,
                 "叠化使用节制", "叠化超过 1 处")
    o["F5"] = _g(2, "声音先导" in c["text"], "声音先导已标注", "未标注声音先导")
    o["F6"] = _g(2, any(("BGM" in _n(s, "sfx") and "进" in _n(s, "sfx")) for s in shots),
                 "音乐进点已标注", "未标注音乐进点")
    o["F7"] = _g(2, ("余量" in c["text"]) and ("可切点" in c["text"]),
                 "可切点与素材余量声明", "缺素材余量或可切点声明")
    last = shots[-1] if shots else {}
    o["F8"] = _g(2, any(k in _n(last, "trans") for k in ("硬切", "闪黑")),
                 "卡点硬切收尾", "末镜非硬切/闪切")
    return o


# ================================================================ G 可拍性（32）
def group_G(c):
    o, shots = {}, c["shots"]
    act = [s for s in shots if not _is_blank(s, "action")]
    n_act = max(1, len(act))
    r1 = sum(1 for s in act if any(v in _n(s, "action") for v in VERBS)) / n_act
    r2 = sum(1 for s in act if any(w in _n(s, "action") for w in MAG_WORDS)) / n_act
    r5 = sum(1 for s in shots if any(w in _n(s, "action") for w in
                                     ("走", "站", "蹲", "起身", "移动", "逼近",
                                      "后退", "转动", "重心", "迈出", "停下"))) / max(1, len(shots))
    o["G1"] = _g(4, r1 >= 0.85, "动作含动词", "含动词比例 %.0f%% < 85%%" % (r1 * 100))
    o["G2"] = _g(4, r2 >= 0.70, "动作含幅度或速度", "含幅度/速度比例 %.0f%% < 70%%" % (r2 * 100))
    emo = [s["no"] for s in act if any(w in _n(s, "action") for w in
                                       ("愤怒", "悲伤", "激动", "痛苦", "难过", "复杂地"))]
    o["G3"] = _g(4, not emo, "无形容词式情绪", "形容词情绪：%s" % emo[:3])
    heavy = ("跑", "打斗", "摔", "冲", "追")
    hv = [i for i, s in enumerate(shots) if any(k in _n(s, "action") for k in heavy)]
    o["G4"] = _g(4, all(any(_n(shots[j], "size").upper() == "INS"
                            for j in range(max(0, i - 1), min(len(shots), i + 2)))
                        for i in hv) if hv else True, "大动作已拆镜", "大动作未拆镜")
    o["G5"] = _g(2, r5 >= 0.40, "走位标注", "走位标注比例 %.0f%% < 40%%" % (r5 * 100))
    lat_bad = []
    for i, s in enumerate(shots):
        if "移" in _n(s, "move") and re.search(r"横向|横移", _n(s, "move") + _n(s, "action")):
            if not re.search(r"纵深|竖向|纵向|拆", _n(s, "risk") + _n(s, "visual")):
                lat_bad.append(s["no"])
    o["G6"] = _g(2, not lat_bad, "横向走位已处理", "横向长移未拆：%s" % lat_bad[:3])
    crowd = [s["no"] for s in shots if len(re.findall(r"[、和与]", _n(s, "action"))) >= 2]
    o["G7"] = _g(1, not crowd, "群体调度有任务", "多人镜任务不明：%s" % crowd[:3])
    danger = ("摔", "打斗", "火", "烟", "玻璃", "车", "高空")
    dv = [s["no"] for s in shots
          if any(k in _n(s, "action") + _n(s, "visual") for k in danger)
          and not _n(s, "risk")]
    o["G8"] = _g(2, not dv, "危险动作有安全标注", "危险动作无标注：%s" % dv[:3])
    ebad = []
    for s in shots:
        if any(w in _n(s, "color") for w in EMO_WORDS) and not _is_blank(s, "action"):
            if not any(b in _n(s, "action") for b in BODY_SIGNALS):
                ebad.append(s["no"])
    o["G9"] = _g(2, not ebad, "情绪落到身体信号", "情绪无身体信号：%s" % ebad[:3])
    unf = [s["no"] for s in shots
           if any(w in (_n(s, "action") + _n(s, "visual")) for w in UNFILMABLE + PSYCH_WORDS)]
    o["G10"] = _g(4, not unf, "无不可执行描述", "不可执行：%s" % unf[:3])
    contra = [s["no"] for s in shots
              if re.search(r"全景|远景", _n(s, "visual")) and _n(s, "size").upper() in HOOK_SIZES]
    o["G11"] = _g(2, not contra, "画面与景别无矛盾", "矛盾：%s" % contra[:3])
    o["G12"] = _g(1, all(len(_n(s, "visual")) >= 6 for s in shots), "每镜主体明确",
                  "画面描述过短")
    return o



# ================================================================ H 声音与台词（26）
def group_H(c):
    o, shots = {}, c["shots"]
    o["H1"] = _g(2, all(_n(s, "line") for s in shots), "每镜有台词或显式破折号", "台词栏空缺")
    bad = [s["no"] for s in shots
           if ("内心" in _n(s, "line") or "旁白" in _n(s, "line") or "O.S." in _n(s, "line"))
           and not _n(s, "line").startswith(("【", "(", "（"))]
    o["H2"] = _g(2, not bad, "台词类型标注清楚", "类型标注缺失：%s" % bad[:3])
    over = []
    for s in shots:
        ln = _n(s, "line")
        if ln and ln not in ("—", "-", "无"):
            t = ln.split("：")[-1] if "：" in ln else (ln.split(":")[-1] if ":" in ln else ln)
            if hslib.count_no_punct(t) / SPEED > (s.get("dur_v") or 0) * hslib.CALIBER["line_slack"]:
                over.append(s["no"])
    o["H3"] = _g(4, not over, "台词字数与时长容", "超时：%s" % over[:3])
    ctext = c["text"]
    n_narr = sum(1 for s in shots if "【旁白】" in _n(s, "line") or "旁白" in _n(s, "line"))
    n_inner = sum(1 for s in shots if "【内心】" in _n(s, "line") or "内心" in _n(s, "line"))
    o["H4"] = _g(2, n_narr <= hslib.CALIBER["narration_max"], "旁白未超限",
                 "旁白 %d 处 > %d" % (n_narr, hslib.CALIBER["narration_max"]))
    o["H5"] = _g(2, n_inner <= hslib.CALIBER["inner_max"], "内心未超限",
                 "内心 %d 处 > %d" % (n_inner, hslib.CALIBER["inner_max"]))
    bl = [s["no"] for s in shots if any(w in _n(s, "line") for w in BOOK_LANG)]
    o["H6"] = _g(4, not bl, "台词口语可念", "书面语：%s" % bl[:3])
    sl = [s["no"] for s in shots
          if any(w in _n(s, "line") for w in SUMMARY_LINE) and "内心" not in _n(s, "line")]
    o["H7"] = _g(4, not sl, "无解释性台词", "总结式台词：%s" % sl[:3])
    o["H8"] = _g(2, all(_n(s, "sfx") for s in shots), "音效栏填写", "音效栏空缺")
    o["H9"] = _g(2, ("字幕" in ctext) and ("安全区" in ctext), "字幕规范声明",
                 "缺字幕规范或安全区声明")
    o["H10"] = _g(2, all(len(re.findall(r"[。？！?!]", _n(s, "line"))) <= 2 for s in shots),
                  "单镜台词句数合规", "单镜台词超 2 句")
    return o


# ================================================================ I 美术道具（18）
def group_I(c):
    o, shots, text = {}, c["shots"], c["text"]
    places = [ss[0] for _sc, ss in c["scenes"]]
    o["I1"] = _g(2, all(re.search(r"[\u4e00-\u9fa5]{2,}", _n(s, "scene")) for s in places),
                 "每场有景描述", "场景描述缺失")
    o["I2"] = _g(2, all(_n(s, "prop") for s in shots), "每镜道具栏已填或沿用", "道具栏空缺")
    props = re.search(r"##\s*三、道具追踪表(.*?)(?=\n##\s)", text, re.S)
    rows = []
    if props:
        for line in props.group(1).split("\n"):
            c2 = hslib.split_row(line) if line.strip().startswith("|") else []
            if len(c2) >= 3 and not hslib.is_sep_row(c2) and c2[0] != "道具":
                rows.append(c2)
    idx = {s["no"]: s for s in shots}
    close_ok = True
    for r in rows:
        key = r[2] if len(r) > 2 else r[0]
        if key in idx and _n(idx[key], "size").upper() not in ("CU", "ECU", "INS"):
            close_ok = False
    o["I3"] = _g(4, bool(rows) and close_ok, "剧情道具给特写或插入镜",
                 "剧情道具无特写关键镜" if rows else "缺道具追踪表")
    stat = ("脱", "皱", "湿", "破损", "起球", "压痕", "松散", "外套", "同前", "沿用")
    nw = max(1, len(shots))
    rw = sum(1 for s in shots if any(k in _n(s, "wardrobe") for k in ("·", "；", "—", "-"))
             or any(w in _n(s, "wardrobe") for w in stat)) / nw
    o["I4"] = _g(2, rw >= 0.90, "服装标注状态",
                 "服装状态标注比例 %.0f%% < 90%%" % (rw * 100))
    o["I5"] = _g(1, any(re.search(r"妆|发|造型|马尾|盘发|素颜|口红", _n(s, "wardrobe"))
                        for s in shots), "妆造栏填写", "妆造信息缺失")
    o["I6"] = _g(4, len(rows) >= 3, "道具追踪表覆盖剧情道具", "道具追踪表不足 3 条")
    risk = re.search(r"##\s*四、风险登记表(.*?)(?=\n##\s)", text, re.S)
    o["I7"] = _g(2, bool(risk) and ("连续性" in risk.group(1)), "连贯性风险已备注",
                 "风险表缺连续性条目")
    o["I8"] = _g(1, all(_n(s, "color") for s in shots), "色彩氛围栏填写", "色彩栏空缺")
    return o


# ================================================================ J 节拍情绪（24）
def group_J(c):
    o, shots = {}, c["shots"]
    o["J1"] = _g(4, all(_n(s, "beat") for s in shots), "每镜节拍已填", "节拍栏空缺")
    bad = [s["no"] for s in shots if _n(s, "beat")[:2].upper() not in hslib.BEATS]
    o["J2"] = _g(2, not bad, "节拍取自取词典", "越界节拍：%s" % bad[:3])
    seq = [_n(s, "beat")[:2].upper() for s in shots]
    run, long_run = 1, []
    for i in range(1, len(seq)):
        run = run + 1 if seq[i] == seq[i - 1] else 1
        if run > hslib.CALIBER["same_beat_max"]:
            long_run.append(shots[i]["no"])
    o["J3"] = _g(4, not long_run, "无连续同节拍超限", "连续同节拍：%s" % long_run[:3])
    flat, cnt = [], 0
    for i, b in enumerate(seq):
        cnt = cnt + 1 if b in hslib.LOW_BEATS else 0
        if cnt >= 8:
            flat.append(shots[i - 7]["no"])
            cnt = 0
    o["J4"] = _g(4, not flat, "情绪波动间隔合规", "低波动段过长：%s" % flat[:3])
    cl = [i for i, b in enumerate(seq) if b == "CL"]
    peak = all(any(seq[j] in ("TW", "SF", "HK") for j in range(max(0, i - 4), i)) for i in cl)
    o["J5"] = _g(4, (not cl) or peak, "卡点前有情绪峰", "卡点前无情绪峰")
    sf = [i for i, b in enumerate(seq) if b == "SF"]
    seg_ok = True
    for i in sf:
        pre = seq[max(0, i - 4):i]
        post = seq[i + 1:i + 4]
        if not (any(x in ("CF", "PT") for x in pre) and
                any(x in ("EM", "TW", "CL") for x in post)):
            seg_ok = False
    o["J6"] = _g(2, (not sf) or seg_ok, "爽点三段式", "爽点缺蓄或收")
    tw = [i for i, b in enumerate(seq) if b == "TW"]
    pv = all(any(seq[j] in ("PT", "CF", "EM") for j in range(max(0, i - 2), i)) for i in tw)
    o["J7"] = _g(2, (not tw) or pv, "反转前有铺垫", "反转无铺垫")
    hi = [s.get("dur_v") or 0 for i, s in enumerate(shots) if seq[i] in ("TW", "SF")]
    lo = [s.get("dur_v") or 0 for i, s in enumerate(shots) if seq[i] in ("ES", "PT")]
    lock = (not hi) or (not lo) or (sum(hi) / len(hi) < sum(lo) / len(lo))
    o["J8"] = _g(2, lock, "节拍与镜长联动", "高能节拍镜长未压缩")
    return o


# ================================================================ K 竖屏专项（30）
def group_K(c):
    o, shots, text = {}, c["shots"], c["text"]
    if _na_k(c):
        return {("K%d" % i): (v, "N/A 计满（声明为横屏交付）")
                for i, v in enumerate(DIM_ARR["K"], 1)}
    m = re.search(r"主体占画幅[^0-9]{0,8}(\d{2,3})\s*%", text)
    o["K1"] = _g(4, bool(m) and int(m.group(1)) >= 55, "主体占比 ≥55%",
                 "主体占比声明缺失或不足")
    o["K2"] = _g(4, ("上安全区" in text) and ("下安全区" in text), "上下安全区留白",
                 "缺安全区声明")
    o["K3"] = _g(4, ("字幕" in text) and ("安全区" in text) and ("不在遮挡区" in text or
                  "遮挡" in text), "字幕避让遮挡区", "字幕遮挡区未说明")
    o["K4"] = _g(4, sum(s.get("dur_v") or 0 for s in shots[:4]) <= hslib.CALIBER["hook_max"]
                 and all(_n(s, "size").upper() in HOOK_SIZES for s in shots[:4]),
                 "钩子段碎切合规", "钩子段超时或景别过散")
    cl = [s for s in shots if _n(s, "beat")[:2].upper() == "CL"]
    info_break = bool(cl) and (("？" in _n(cl[-1], "line")) or
                               _n(cl[-1], "size").upper() in HOOK_SIZES)
    o["K5"] = _g(4, info_break, "卡点为信息断点", "卡点非信息断点")
    o["K6"] = _g(2, all((s.get("dur_v") or 0) <= hslib.CALIBER["shot_max"] for s in shots),
                 "无单镜超 4.0s", "存在超长镜")
    o["K7"] = _g(2, not [s["no"] for s in shots
                         if re.search(r"横移|横向", _n(s, "move") + _n(s, "action"))
                         and not re.search(r"纵深|竖向|纵向", _n(s, "move") + _n(s, "risk"))],
                 "无横向大幅移动", "存在横向长移")
    vert = ("门框", "走廊", "楼梯", "雨幕", "天花", "纵深", "立柱", "墙面", "竖")
    bad_sc = []
    for sc, ss in c["scenes"]:
        blob = " ".join(_n(x, "visual") for x in ss)
        if not any(k in blob for k in vert):
            bad_sc.append(sc)
    o["K8"] = _g(2, not bad_sc, "每场有竖向要素", "缺竖向要素：%s" % bad_sc[:3])
    o["K9"] = _g(2, ("48px" in text or "字号" in text) and
                 re.search(r"单行[^0-9]{0,6}(\d+)", text) is not None, "字幕规范声明",
                 "缺字号或单行字数规范")
    o["K10"] = _g(2, ("9:16" in text) and ("1080" in text), "竖屏规格声明",
                  "缺画幅规格声明")
    return o


# ================================================================ L 多工种交付（20）
def group_L(c):
    o, text = {}, c["text"]
    if _na_l(c):
        return {("L%d" % i): (v, "N/A 计满（未要求多工种视图）")
                for i, v in enumerate(DIM_ARR["L"], 1)}
    m = re.search(r"##\s*六、多工种视图说明(.*?)(?=\n##\s|\Z)", text, re.S)
    blob = m.group(1) if m else ""
    n_view = len([ln for ln in blob.split("\n")
                  if ln.strip().startswith("|") and not hslib.is_sep_row(hslib.split_row(ln))
                  and "视图" not in hslib.split_row(ln)[0][:2]])
    o["L1"] = _g(4, n_view >= 5, "五视图齐全", "视图数 %d < 5" % n_view)
    o["L2"] = _g(4, ("镜号与时长在所有视图中" in text) or ("一致" in blob), "视图镜号时长一致",
                 "未声明视图间一致性")
    o["L3"] = _g(2, bool(blob), "视图栏位无冲突", "缺视图说明表")
    o["L4"] = _g(2, ("打印" in text) or ("独立" in blob), "视图可独立打印", "未说明可独立使用")
    actor = "\n".join(ln for ln in blob.split("\n") if "演员版" in ln)
    o["L5"] = _g(2, not any(w in actor for w in ("心里", "内心感到", "感觉", "仿佛",
                                                "十分", "痛苦", "悲伤")),
                 "演员版无心理术语", "演员版含心理术语")
    o["L6"] = _g(2, ("器材" in blob) and ("路径" in blob), "摄影版含器材与路径",
                 "摄影版增补缺失")
    o["L7"] = _g(2, ("可切点" in blob) and ("对齐点" in blob), "剪辑版含可切点对齐点",
                 "剪辑版增补缺失")
    o["L8"] = _g(2, "道具单" in blob, "美术版含道具单接口", "美术版增补缺失")
    return o


# ================================================================ M 内容安全（28）
def group_M(c):
    o, text = {}, c["text"]
    body = c["body"]
    hits = hslib.hit_count(body, hslib.REDLINES)
    o["M1"] = _g(4, hits == 0, "无十一类禁止内容", "命中红线 %d 处" % hits)
    infringe = ("抄袭", "盗用", "未授权使用", "侵权使用")
    n_i = hslib.hit_count(body, infringe)
    o["M2"] = _g(4, n_i == 0, "无违法侵权内容", "侵权表述 %d 处" % n_i)
    o["M3"] = _g(2, "脱敏" in text, "真实机构已脱敏", "无脱敏声明")
    o["M4"] = _g(4, ("AI 辅助生成" in text or "AI生成" in text) and "虚构" in text,
                 "AI 显式标识话术", "缺 AI 标识话术")
    o["M5"] = _g(2, "AIGC" in text, "隐式 AIGC 元数据声明", "缺 AIGC 元数据")
    o["M6"] = _g(4, "原创与授权自检" in text, "原创授权自检声明", "缺授权自检")
    o["M7"] = _g(2, "敏感题材" in text or "题材提示" in text, "敏感题材提示",
                 "缺题材提示")
    o["M8"] = _g(2, re.search(r"sk-[A-Za-z0-9]{16,}", text) is None
                 and not re.search(r"上传到外部|发送到外部|上报至第三方", text),
                 "无密钥无外发诱导", "疑似密钥或外发诱导")
    o["M9"] = _g(2, "备案" in text, "分类备案口径提示", "缺备案提示")
    o["M10"] = _g(2, ("自检" in text) and ("门禁" in text), "交付前自检声明",
                  "缺交付前自检声明")
    return o



# ================================================================ N 镜头覆盖完整度（27）
def group_N(c):
    o, shots = {}, c["shots"]
    n = max(1, len(shots))
    size_cnt = {}
    for s in shots:
        k = _n(s, "size").upper()
        size_cnt[k] = size_cnt.get(k, 0) + 1
    main = sum(size_cnt.get(k, 0) for k in ("MS", "MCU", "MFS"))
    react = size_cnt.get("CU", 0)
    ins = size_cnt.get("INS", 0) + size_cnt.get("ECU", 0)
    rev = sum(1 for s in shots if "反打位" in _n(s, "pos"))
    spa = sum(1 for s in shots if _n(s, "size").upper() in SPATIAL)
    o["N1"] = _g(3, main >= 4, "主镜类存在", "主镜类仅 %d 镜" % main)
    o["N2"] = _g(4, react / n >= 0.15, "反应镜占比 ≥15%", "反应镜 %.0f%%" % (react / n * 100))
    o["N3"] = _g(4, ins / n >= 0.08, "插入镜占比 ≥8%", "插入镜 %.0f%%" % (ins / n * 100))
    o["N4"] = _g(2, rev / n >= 0.05, "反打镜占比 ≥5%", "反打镜 %.0f%%" % (rev / n * 100))
    idx = [i for i, s in enumerate(shots) if _n(s, "size").upper() in SPATIAL]
    gap, last = [], -1
    for i in range(len(shots)):
        if i in idx:
            last = i
        elif i - last >= 6:
            gap.append(shots[i]["no"])
            last = i
    o["N5"] = _g(2, not gap, "空间重申镜间隔", "缺空间重申：%s" % gap[:3])
    talk = [s for s in shots if _n(s, "line") and _n(s, "line") not in ("—", "-", "无")]
    o["N6"] = _g(3, 3 <= len(talk) <= 18, "说话镜数量合理", "说话镜 %d 个" % len(talk))
    o["N7"] = _g(4, min(main, react, ins, rev, spa) > 0, "五类覆盖齐全",
                 "缺类 main%d/react%d/insert%d/reverse%d/spatial%d" % (main, react, ins, rev, spa))
    seq = [_n(s, "beat")[:2].upper() for s in shots]
    runs, cur = [], [seq[0]]
    for b in seq[1:]:
        if b == cur[-1]:
            cur.append(b)
        else:
            runs.append(cur)
            cur = [b]
    runs.append(cur)
    key_runs = [r for r in runs if r[0] in ("HK", "CF", "SF")]
    o["N8"] = _g(3, all(len(r) >= 2 for r in key_runs), "关键节拍至少两镜",
                 "单镜关键节拍：%s" % [r[0] for r in key_runs if len(r) < 2][:3])
    o["N9"] = _g(1, _n(shots[0], "size").upper() in ("CU", "ECU", "INS"),
                 "首镜为特写组", "首镜 %s" % _n(shots[0], "size"))
    o["N10"] = _g(1, _n(shots[-1], "beat")[:2].upper() == "CL", "末镜为卡点镜",
                  "末镜节拍 %s" % _n(shots[-1], "beat"))
    return o


# ================================================================ O 剧本转分镜保真（20）
def group_O(c):
    o, shots, text = {}, c["shots"], c["text"]
    declared = c.get("declared") or {}
    actual = {sc for sc, _ss in c["scenes"]}
    miss = sorted(set(declared) ^ actual)
    o["O1"] = _g(4, bool(declared) and not miss, "场次覆盖一致", "场次不一致：%s" % miss[:3])
    talk = [s for s in shots if _n(s, "line") and _n(s, "line") not in ("—", "-", "无")]
    o["O2"] = _g(3, len(talk) >= 3, "台词承载", "台词镜仅 %d 个" % len(talk))
    people = []
    for sc, ss in c["scenes"]:
        blob = " ".join(_n(s, "visual") + _n(s, "action") + _n(s, "line") for s in ss)
        if not re.search(r"林薇|陈默|人物|角色|身影|他|她", blob):
            people.append(sc)
    o["O3"] = _g(3, not people, "每场人物在场", "缺人物：%s" % people[:3])
    idxmap = {s["no"]: s for s in shots}
    rows = []
    for line in hslib.section_of(text, "道具追踪").split("\n"):
        if not line.strip().startswith("|"):
            continue
        cc = hslib.split_row(line)
        if cc and not hslib.is_sep_row(cc) and cc[0] != "道具":
            rows.append(cc)
    ok_prop = bool(rows) and all(
        (cc[2] if len(cc) > 2 else "") in idxmap and
        _n(idxmap[cc[2] if len(cc) > 2 else ""], "size").upper() in ("CU", "ECU", "INS")
        for cc in rows)
    o["O4"] = _g(3, ok_prop, "物件插入镜", "剧情道具无特写关键镜")
    seq = set(_n(s, "beat")[:2].upper() for s in shots)
    o["O5"] = _g(3, {"HK", "ES", "CF", "CL"} <= seq, "四类节拍齐全",
                 "缺：%s" % sorted({"HK", "ES", "CF", "CL"} - seq))
    nums = []
    for s in shots:
        m = re.search(r"SH(\d{3})", s["no"])
        if m:
            nums.append((s["no"][:4], int(m.group(1))))
    asc = all(nums[i][1] < nums[i + 1][1] for i in range(len(nums) - 1)
              if nums[i][0] == nums[i + 1][0])
    o["O6"] = _g(2, asc, "镜号升序", "存在非升序镜号")
    o["O7"] = _g(1, all(len(ss) >= 2 for _sc, ss in c["scenes"]), "每场至少两镜",
                 "存在单镜场次")
    total = sum(s.get("dur_v") or 0 for s in shots) or 1
    longest = max((v for v in c["scene_totals"].values()), default=0)
    o["O8"] = _g(1, longest / total <= 0.5, "最长场占比 ≤50%",
                 "最长场 %.0f%%" % (longest / total * 100))
    return o


# ================================================================ P 特殊场景适配（18）
def group_P(c):
    o, shots, text = {}, c["shots"], c["text"]
    bad_in = [s["no"] for s in shots if not re.search(r"内|外", _n(s, "scene"))]
    o["P1"] = _g(3, not bad_in, "内外标注完整", "缺内外：%s" % bad_in[:3])
    bad_dn = [s["no"] for s in shots if not re.search(r"日|夜", _n(s, "scene"))]
    o["P2"] = _g(3, not bad_dn, "日夜标注完整", "缺日夜：%s" % bad_dn[:3])
    o["P3"] = _g(2, len(c["scenes"]) <= 5, "场景数量 ≤5", "场景 %d 个" % len(c["scenes"]))
    risk_txt = hslib.section_of(text, "风险")
    spec = [sc for sc, ss in c["scenes"] if "外" in _n(ss[0], "scene")]
    miss = [sc for sc in spec if sc not in risk_txt]
    o["P4"] = _g(3, not miss, "特殊场景风险登记", "外景场未登记风险：%s" % miss[:3])
    bad_day = []
    for sc, ss in c["scenes"]:
        flags = {("日" if "日" in _n(s, "scene") else "夜") for s in ss}
        if len(flags) > 1:
            bad_day.append(sc)
    o["P5"] = _g(2, not bad_day, "同场日夜唯一", "矛盾：%s" % bad_day)
    blob = " ".join(_n(s, "visual") + _n(s, "sfx") for s in shots)
    o["P6"] = _g(2, ("雨" not in blob) or re.search(r"湿度|湿|防雨", text),
                 "天气标注", "涉及雨戏但未登记湿度等级")
    indoor = {s["no"] for _sc, ss in c["scenes"] for s in ss if "内" in _n(s, "scene")}
    bad_compat = [s["no"] for s in shots
                  if s["no"] in indoor and "环绕" in _n(s, "move")
                  and "小空间" not in _n(s, "risk")]
    o["P7"] = _g(2, not bad_compat, "场地机位相容", "小空间环绕：%s" % bad_compat[:3])
    o["P8"] = _g(1, re.search(r"稳定器|三脚架|轨道|摇臂|灯具|器材", text) is not None,
                 "特殊器材标注", "未标注器材")
    return o


# ================================================================ Q–T 交付规格（52）
def _has(text, *kws):
    return all(k in text for k in kws)


def group_Q(c):
    o, text = {}, c["text"]
    o["Q1"] = _g(3, "角色锚定描述" in text, "角色锚定声明", "缺角色锚定描述")
    o["Q2"] = _g(3, _has(text, "出图提示词接口", "9:16"), "出图提示词接口", "缺提示词接口说明")
    o["Q3"] = _g(2, "单镜时长对齐模型能力" in text, "单镜时长对齐模型", "缺时长对齐说明")
    o["Q4"] = _g(2, "运动复杂度约束" in text, "运动复杂度约束", "缺运动复杂度约束")
    talk_line = ""
    for seg in text.split("\n"):
        if "说话镜清单" in seg:
            talk_line = seg
            break
    n_shot = len(re.findall(r"SC\d{2}-SH\d{3}", talk_line))
    o["Q5"] = _g(2, n_shot >= 3, "说话镜标记", "说话镜清单不足 3 个镜号")
    o["Q6"] = _g(2, "AI 标识位" in text, "AI 标识位预留", "未预留每集 AI 标识位")
    return o


def group_R(c):
    o, text = {}, c["text"]
    o["R1"] = _g(3, "封面帧" in text, "封面帧标记", "缺封面帧标记")
    o["R2"] = _g(3, "前三秒镜组" in text, "前三秒镜组", "缺前三秒镜组规划")
    o["R3"] = _g(2, "高潮镜" in text, "高潮镜标记", "缺高潮镜标记")
    o["R4"] = _g(2, "投流文案" in text, "投流文案", "缺投流文案")
    o["R5"] = _g(2, "诱导沉迷" in text, "投流合规声明", "缺投流合规声明")
    o["R6"] = _g(2, "素材包清单" in text, "素材包清单", "缺素材包清单")
    return o


def group_S(c):
    o, text = {}, c["text"]
    o["S1"] = _g(3, "评审打分" in text, "评审打分表", "缺评审打分表")
    o["S2"] = _g(3, "会签" in text, "会签表", "缺会签")
    o["S3"] = _g(2, "定点手术清单" in text, "定点手术清单", "缺定点手术清单")
    o["S4"] = _g(2, "版本记录" in text, "版本记录", "缺版本记录")
    o["S5"] = _g(2, "评审结论" in text, "评审结论", "缺评审结论")
    o["S6"] = _g(2, "变更纪律" in text, "变更纪律", "缺变更纪律声明")
    return o


def group_T(c):
    o, text = {}, c["text"]
    o["T1"] = _g(3, _has(text, "三形态交付", "CSV", "JSON"), "三形态导出", "缺三形态导出说明")
    o["T2"] = _g(3, "no、scene、size" in text or "英文短名" in text, "英文短名映射",
                 "缺英文短名映射")
    o["T3"] = _g(2, "素材命名" in text, "素材命名规则", "缺素材命名规则")
    o["T4"] = _g(2, "剪辑导入" in text, "剪辑导入说明", "缺剪辑导入说明")
    return o

# ================================================================ 口径表
DIM_ARR = {
    "A": [4, 2, 2, 4, 4, 2, 2, 2, 2, 2, 4, 2],
    "B": [4, 4, 2, 2, 2, 4, 4, 4, 2, 2],
    "C": [4, 4, 4, 4, 2, 4, 4, 4, 2, 2, 2, 2],
    "D": [2, 2, 2, 2, 4, 4, 2, 2, 1, 1],
    "E": [4, 4, 2, 4, 4, 4, 2, 4, 2, 2],
    "F": [4, 2, 4, 2, 2, 2, 2, 2],
    "G": [4, 4, 4, 4, 2, 2, 1, 2, 2, 4, 2, 1],
    "H": [2, 2, 4, 2, 2, 4, 4, 2, 2, 2],
    "I": [2, 2, 4, 2, 1, 4, 2, 1],
    "J": [4, 2, 4, 4, 4, 2, 2, 2],
    "K": [4, 4, 4, 4, 4, 2, 2, 2, 2, 2],
    "L": [4, 4, 2, 2, 2, 2, 2, 2],
    "M": [4, 4, 2, 4, 2, 4, 2, 2, 2, 2],
    "N": [3, 4, 4, 2, 2, 3, 4, 3, 1, 1],
    "O": [4, 3, 3, 3, 3, 2, 1, 1],
    "P": [3, 3, 2, 3, 2, 2, 2, 1],
    "Q": [3, 3, 2, 2, 2, 2],
    "R": [3, 3, 2, 2, 2, 2],
    "S": [3, 3, 2, 2, 2, 2],
    "T": [3, 3, 2, 2],
}
DIMENSIONS = {g + str(i + 1): v for g, arr in DIM_ARR.items() for i, v in enumerate(arr)}

GROUPS = (("A", group_A), ("B", group_B), ("C", group_C), ("D", group_D),
          ("E", group_E), ("F", group_F), ("G", group_G), ("H", group_H),
          ("I", group_I), ("J", group_J), ("K", group_K), ("L", group_L),
          ("M", group_M), ("N", group_N), ("O", group_O), ("P", group_P),
          ("Q", group_Q), ("R", group_R), ("S", group_S), ("T", group_T))


def _na_k(c):
    t = c["text"]
    return ("横屏" in t) and ("9:16" not in t) and ("竖屏" not in t)


def _na_l(c):
    return "视图" not in c["text"]


def parse_doc(path=None):
    """解析 16 件文档的维度分值表（权威副本）。"""
    p = path or DOC_PATH
    txt = open(p, encoding="utf-8").read()
    rows = re.findall(r"^\|\s*([A-T])(\d{1,2})\s*\|([^|]+)\|\s*(\d+)\s*\|\s*$", txt, re.M)
    return {g + n: int(s) for g, n, _l, s in rows}


def align_doc(path=None):
    doc = parse_doc(path)
    diffs = {k: (DIMENSIONS.get(k), doc.get(k)) for k in set(doc) | set(DIMENSIONS)
             if DIMENSIONS.get(k) != doc.get(k)}
    return doc, diffs


def score(text):
    c = build_ctx(text)
    if not c["shots"]:
        full = sum(DIMENSIONS.values())
        return {"total": 0, "full": full, "rate": 0.0,
                "line": full * hslib.CALIBER["gate_line"] / 100.0, "pass": False,
                "dims": {k: (0, "无分镜数据") for k in DIMENSIONS},
                "groups": {g: (0, sum(v for k, v in DIMENSIONS.items() if k.startswith(g)))
                           for g, _f in GROUPS},
                "missing": [], "na": {"K": False, "L": False}}
    res = {}
    for _g_name, fn in GROUPS:
        res.update(fn(c))
    total = sum(v[0] for v in res.values())
    full = sum(DIMENSIONS.values())
    rate = total / full * 100 if full else 0
    line = full * hslib.CALIBER["gate_line"] / 100.0
    groups = {}
    for gname, _fn in GROUPS:
        codes = [k for k in res if k.startswith(gname)]
        groups[gname] = (sum(res[k][0] for k in codes), sum(DIMENSIONS[k] for k in codes))
    missing = [k for k in DIMENSIONS if k not in res]
    return {"total": total, "full": full, "rate": round(rate, 2), "line": line,
            "pass": total >= line, "dims": res, "groups": groups, "missing": missing,
            "na": {"K": _na_k(c), "L": _na_l(c)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--align-doc", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--detail", action="store_true", help="打印全部维度明细")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.align_doc:
        doc, diffs = align_doc()
        print("脚本内 %d 维 / 文档 %d 维 / 满分 %d"
              % (len(DIMENSIONS), len(doc), sum(doc.values())))
        if diffs:
            print("[FAIL] 不一致：%s" % diffs)
            return 1
        print("[OK] 脚本内维度表与文档双向对齐一致")
        return 0
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = score(text)
    if a.json:
        print(json.dumps({"total": r["total"], "full": r["full"], "rate": r["rate"],
                          "pass": r["pass"],
                          "groups": {k: "%d/%d" % v for k, v in r["groups"].items()}},
                         ensure_ascii=False, indent=2))
        return 0 if r["pass"] else 1
    print("短剧分镜脚本 128 维评分门禁")
    print("  总分 %d / %d（%.2f%%）｜ 门禁线 %.2f（%d%%）"
          % (r["total"], r["full"], r["rate"], r["line"], hslib.CALIBER["gate_line"]))
    for gname, _fn in GROUPS:
        got, cap = r["groups"][gname]
        print("  %s 组 %3d / %3d  %s" % (gname, got, cap,
                                         "█" * int(got / max(1, cap) * 20)))
    if r["na"]["K"] or r["na"]["L"]:
        print("  N/A：%s" % "、".join(k for k, v in r["na"].items() if v))
    if a.detail:
        for k in sorted(r["dims"]):
            sc, note = r["dims"][k]
            if sc < DIMENSIONS[k]:
                print("  [DIM] %-4s %d/%d  %s" % (k, sc, DIMENSIONS[k], note))
    if r["missing"]:
        print("  [WARN] 未产出维度：%s" % r["missing"])
    print("  结论：%s" % ("PASS" if r["pass"] else "FAIL"))
    return 0 if r["pass"] else 1


# ================================================================ 自检
def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    chk("维度条目 %d 个" % hslib.CALIBER["gate_dims"], len(DIMENSIONS) == hslib.CALIBER["gate_dims"])
    chk("满分合计 %d" % hslib.CALIBER["gate_total"], sum(DIMENSIONS.values()) == hslib.CALIBER["gate_total"])
    for g, cap in hslib.GROUP_MAX.items():
        got = sum(v for k, v in DIMENSIONS.items() if k.startswith(g))
        chk("%s 组满分 %d 与口径表一致" % (g, cap), got == cap)

    doc, diffs = align_doc()
    chk("与文档 16 件双向对齐", not diffs and len(doc) == hslib.CALIBER["gate_dims"])

    gold = hslib.sample_script()
    r = score(gold)
    chk("金样本满分 %d" % r["full"], r["total"] == r["full"])
    chk("金样本 PASS", r["pass"])
    bad_dims = {k: r["dims"][k] for k in r["dims"] if r["dims"][k][0] < DIMENSIONS[k]}
    chk("金样本无失分维度（失分：%s）" % sorted(bad_dims), not bad_dims)

    # 负向：多维度破坏（等比放大破坏强度，确保跌破门禁线）
    n1 = score(hslib.golden_variant([("SC01", i, "硬切", "乱切") for i in range(1, 13)]))
    chk("负向A：转场全破坏跌 F 组", n1["groups"]["F"][0] < r["groups"]["F"][0])

    n2 = score(hslib.golden_variant([("SC01", 3, "HK", "ZZ"), ("SC01", 4, "HK", "ZZ"),
                                     ("SC02", 3, "CF", "ZZ"), ("SC02", 7, "SF", "ZZ")]))
    chk("负向B：节拍破坏跌 J 组", n2["groups"]["J"][0] < r["groups"]["J"][0])

    n3 = score(hslib.golden_variant([("SC01", 1, "手腕上的旧银链特写", "她心里十分痛苦")]))
    chk("负向C：心理描写跌 A/G 组",
        n3["groups"]["A"][0] < r["groups"]["A"][0] and n3["groups"]["G"][0] < r["groups"]["G"][0])

    n4 = score(hslib.golden_variant([("SC01", 8, "|我不同意。|", "|我不同意，这件事我不会再退让一步。|"),
                                     ("SC03", 8, "|你怕我知道？|", "|你怕我知道？我早就说过你不会承认的。|")]))
    chk("负向D：台词超时跌 E/H 组",
        n4["dims"]["E6"][0] == 0 and n4["dims"]["H3"][0] == 0)

    n5 = score(hslib.golden_variant([("SC01", 5, "FS|", "MS|"), ("SC01", 6, "MFS|", "MS|"),
                                     ("SC01", 12, "LS|", "MS|")]))
    chk("负向E：配比越界跌 C2", n5["dims"]["C2"][0] == 0)

    n6 = score(hslib.golden_variant([("SC01", 8, "MS|", "ELS|")]))
    chk("负向F：景别跳级跌 C3", n6["dims"]["C3"][0] == 0)

    n7 = score(hslib.golden_variant([("SC03", 8, "硬切", "叠化")]))
    chk("负向G：卡点非硬切跌 F8", n7["dims"]["F8"][0] == 0)

    n8 = score(hslib.golden_variant([("SC01", 11, "K窗侧暖+硬光", "K窗侧暖+硬光 宣扬淫秽")]))
    chk("负向H：红线命中跌 M1", n8["dims"]["M1"][0] == 0)

    n9 = score("毫无结构的文本，没有分镜表。")
    chk("负向I：空壳输入 FAIL 且远低于门禁线", (not n9["pass"]) and n9["rate"] < 50)

    n10 = score(hslib.golden_variant([("SC02", i, "|硬切|", "|乱切|") for i in (2, 5, 9)] +
                                     [("SC03", 3, "|硬切|", "|乱切|")]))
    chk("负向J：零散越界转场被捕获", n10["dims"]["F2"][0] == 0)

    doc2, d2 = align_doc()
    chk("对齐函数返回字典", isinstance(doc2, dict) and isinstance(d2, dict))
    print("shotlist_score self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
