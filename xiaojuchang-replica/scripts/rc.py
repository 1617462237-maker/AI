#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小剧场复刻 v1.0 —— 流水线主控

用法: python rc.py <command> <work> [args...]
所有子命令第一个位置参数都是 work 目录（留档目录），jwt.txt 放在 work 下。
"""
import os
import sys
import io
import json
import time
import re
import difflib
import shutil
import argparse
import subprocess
import urllib.request
import urllib.error

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

BASE = "https://ec.adsl.cn/prod-api"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.join(SKILL_DIR, "scripts")

# 视觉模型通道（实测结论见 references/api.md）
VISION_MODELS = ["qwen4-max", "qwen3.8-max"]
# 注意：TEXT_MODELS 用于平台侧建任务（textModel/visionModel 会做可调用校验），
# 与本地视觉分析用的模型不是同一套白名单。实测平台侧可用 deepseek-flash。
PLATFORM_TEXT_MODELS = ["deepseek-flash"]
TEXT_MODELS = PLATFORM_TEXT_MODELS
DEFAULT_GEN_MODEL = "doubao-seedance-2-0-mini"
TRANSCRIPT_MODELS = ["qwen-audio-3.0-asr-flash"]   # 建任务期会校验可调用，实测此模型可用

MIN_SHOT_DUR, MAX_SHOT_DUR = 4, 15

# v1.4 造型口径：ref = 造型全取参考图（含服装鞋袜，正文不写服装）；src = 只换脸，服装沿用原片
LOOK_DEFAULT = "ref"
# v1.5 提速口径：用户把上限从 1.15 提到 1.20，但只允许这几档整数刻度。
# 理由：24fps × 1.20 = 28.8fps，非整数倍率会让帧落不到时间轴上，只能靠丢/补帧，
# 越随意越顿。固定刻度 + 统一输出 30fps CFR，把丢帧变成极低频率的补帧，肉眼无感。
MAX_SPEED = 1.20
SPEED_STEPS = (1.00, 1.05, 1.10, 1.15, 1.20)
OUT_FPS = 30              # 提速后统一输出帧率，比 24fps 掉帧观感稳
LANG_DEFAULT = "en"       # 海外线：台词/字幕/元数据默认英语
_LANG_LABEL = {
    "en": "英语（English，美式口音）",
    "zh": "中文（普通话）",
    "ja": "日语",
    "ko": "韩语",
    "th": "泰语",
    "id": "印尼语",
    "es": "西班牙语",
    "pt": "葡萄牙语",
}

DERIVED_DIRS = ("_diag", "frames", "segments", "_audit", "_chk")


# ---------------------------------------------------------------- 基础工具

def wpath(work, *parts):
    return os.path.join(work, *parts)


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def read_text(path, default=""):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ---------------------------------------------------------------- v1.4 造型口径

def get_look(work):
    """读 work/ref.json 的 look 字段；未设置时按默认 ref"""
    return (read_json(wpath(work, "ref.json"), {}) or {}).get("look") or LOOK_DEFAULT


def assert_user_ref(path):
    """参考图必须是用户提供的原始图，不许用生成帧/裁剪帧顶替。
    v1.3 实测事故：为救镜3 把参考图换成 _diag/ref_child.jpg（从已生成镜4 裁出），
    结果原片服装被锁进参考位，全片造型都跟着原片走。"""
    p = os.path.abspath(path).replace("\\", "/").lower()
    for d in DERIVED_DIRS:
        if ("/%s/" % d.lower()) in p:
            die("参考图非法：%s\n"
                "  它位于 %s/ 这类派生目录下，多半是从生成帧裁出来的。\n"
                "  v1.4 硬规则：参考图只收用户原始图——用生成帧当参考，会把原片服装一起锁进去。\n"
                "  确实要用裁剪图，请把成品另存到 work 目录外再传，并在 ref.json 里写明来源。" % (path, d))


# 造型短语：只改「主体 + 穿/身着 + 衣物串」这一种结构，不动背景人群的服装描写
CLOTH_RX = re.compile(
    r"上衣|衬衫|T恤|卫衣|毛衣|开衫|外套|西装|背带裙|连衣裙|半身裙|短裙|长裤|短裤|裤子|"
    r"短袜|袜子|皮鞋|短靴|靴子|球鞋|运动鞋|布鞋|围巾|鸭舌帽|帽子|裙|鞋|靴|袜|裤|"
    # v2.0 补：浴巾/泳装/礼服这类非"衣裤"造型，漏了会把浴巾镜头原样留住
    r"浴巾|毛巾|浴袍|睡衣|内衣|泳装|泳衣|比基尼|礼服|旗袍|风衣|大衣|夹克|马甲|背心|"
    r"短袖|长袖|领带|腰带|手套|披肩|斗篷"
)
HAIR_RX = re.compile(
    r"金发|银发|黑发|红发|棕发|白发|灰发|长发|短发|卷发|直发|马尾|刘海|发色|挑染|发梢|盘发|辫子|"
    r"金色长|棕色长|深棕|浅棕|亚麻色"
)
WEAR_RX = re.compile(r"穿|身着|身穿|套着|服装|造型|搭配")
CLAUSE_SPLIT = re.compile(r"([，,；;。])")

LOOK_TOKEN = "按参考图造型"


def strip_wardrobe(text, token="@图片1"):
    """look=ref 时把「@图片1 穿…」这一类服装描写换成「按参考图造型」。
    只动目标角色（token / 她 / 孩子），背景人群（哀悼者、被绑女子…）的服装描写一律保留。
    文字权重高于图，留着服装文字，参考图永远拉不回来。"""
    hit = 0

    def cloth(span):
        return bool(CLOTH_RX.search(span))

    # ① 「穿白色…的@图片1」→「@图片1」
    def _a(m):
        nonlocal hit
        span = m.group(1)
        if cloth(span):
            hit += 1
            return token
        return m.group(0)
    text = re.sub(r"([^，。；]{0,60}?的)" + re.escape(token), _a, text)

    # ② 「@图片1，穿白色…（到句末）」→「@图片1，按参考图造型」
    def _b(m):
        nonlocal hit
        span = m.group(2)
        if cloth(span):
            hit += 1
            return m.group(1) + "，按参考图造型"
        return m.group(0)
    text = re.sub(r"(" + re.escape(token) + r")([，,]?\s*(?:身)?穿[^。；]{0,120})", _b, text)

    # ③ 逐句判定：这段文字是不是在写"这个角色"的服装
    parts = CLAUSE_SPLIT.split(text)
    for i in range(0, len(parts), 2):
        clause = parts[i]
        if not clause.strip():
            continue
        # 背景人群、被绑女子、路人：一律不动。
        # v2.0：不能只凭"女子"就跳过——主角常被写成"女子"，一刀切会让浴巾/服装描写全部漏网。
        if re.search(r"哀悼者|人群|众人|路人|保镖|司机|店员|宾客|围观|乘客|船员", clause):
            continue
        if re.search(r"女子|女性|男性|女人|男子", clause) and \
           re.search(r"被绑|背景|远处|身旁|旁边|周围|其他|另一|群|众|路人|对面|地上|角落|身后|两侧", clause):
            continue
        has_cloth = bool(CLOTH_RX.search(clause))
        multi_cloth = len(CLOTH_RX.findall(clause)) >= 2
        wear_verb = bool(re.search(r"穿|身着|身穿|套着|裹|披|围|系|戴|搭配|裙摆|衣摆|袖口|裙身|露出", clause))
        color_wear = bool(re.search(r"穿[^，。；]{0,12}色", clause))
        pronoun = bool(re.search(r"她|他|小女孩|孩子|幼儿|@图片1", clause))
        negated = bool(re.match(r"^\s*(不穿|不系|没有穿|未穿|从不穿)", clause))
        if negated or multi_cloth or (has_cloth and (wear_verb or pronoun)) or (color_wear and (wear_verb or pronoun)):
            parts[i] = ""
            hit += 1
    text = "".join(parts)

    text = re.sub(LOOK_TOKEN + r"(?:[、，,]" + LOOK_TOKEN + r")+", LOOK_TOKEN, text)
    # 善后：清掉因删句留下的空标点
    text = re.sub(r"[、，]\s*(?=[，、；;。\n])", "", text)
    text = re.sub(r"([，；])[，；]+", r"\1", text)
    text = re.sub(r"[；;]\s*[。\.]", "。", text)
    text = re.sub(r"，，+", "，", text)
    text = re.sub(r"；\s*；+", "；", text)
    text = re.sub(r"^\s*[，；]+", "", text, flags=re.M)
    return text, hit


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def sh(cmd, check=True):
    print("+ " + " ".join(cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode != 0:
        die("命令失败: %s\n%s\n%s" % (" ".join(cmd), p.stdout[-2000:], p.stderr[-2000:]))
    return p


def jwt(work):
    path = wpath(work, "jwt.txt")
    if not os.path.exists(path):
        die("缺少 %s —— 从网页登录后复制 Admin-Token 存进该文件" % path)
    return read_text(path).strip()


def api(method, path, work, body=None, timeout=60, raw=False):
    url = BASE + path if path.startswith("/") else path
    data = None
    # 对象存储直链（非平台域名）不能带 Bearer，否则 OBS 报 Unsupported Authorization Type
    is_ext = not (path.startswith("/") or url.startswith(BASE))
    headers = {"Content-Type": "application/json"}
    if not is_ext:
        headers["Authorization"] = "Bearer " + jwt(work)
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            buf = r.read()
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        die("HTTP %s %s %s\n%s" % (e.code, method, path, txt[:1500]))
    except Exception as e:
        die("%s %s 请求异常: %r" % (method, path, e))
    if raw:
        return buf
    try:
        return json.loads(buf.decode("utf-8"))
    except Exception:
        die("响应非 JSON: %s" % buf[:500])


# ---------------------------------------------------------------- S1 时长基准 + 抽帧

def probe_media(path):
    p = sh(["ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", path], check=False)
    if p.returncode != 0:
        die("ffprobe 失败: %s" % p.stderr[-800:])
    info = json.loads(p.stdout)
    fmt = info.get("format", {})
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, den = (v.get("r_frame_rate") or "0/1").split("/")
    fps = round(float(num) / float(den), 3) if float(den) else 0.0
    return {
        "path": os.path.abspath(path),
        "duration": round(float(fmt.get("duration") or 0), 3),
        "width": v.get("width"),
        "height": v.get("height"),
        "fps": fps,
        "vcodec": v.get("codec_name"),
        "acodec": (a or {}).get("codec_name"),
        "has_audio": a is not None,
        "bitrate": fmt.get("bit_rate"),
    }


def cmd_init(work):
    for d in ["", "frames", "frames/small", "shots", "judge", "segments", "logs"]:
        os.makedirs(wpath(work, d) if d else work, exist_ok=True)
    print("已建工作目录: %s" % os.path.abspath(work))
    if not os.path.exists(wpath(work, "jwt.txt")):
        print("提醒: 把 Admin-Token 写入 %s" % wpath(work, "jwt.txt"))
        write_text(wpath(work, "jwt.txt"), "")


def cmd_probe(work, video, fps=5):
    meta = probe_media(video)
    # v2.0 修复：probe 不能整份覆盖 source_meta.json——upload 写进去的 videoId
    # 会被冲掉，create 时又报"缺少源片素材 id"。
    old = read_json(wpath(work, "source_meta.json"), {}) or {}
    old.update(meta)
    meta = old
    meta["sample_fps"] = fps
    meta["total_frames"] = int(round(meta["duration"] * fps))
    write_json(wpath(work, "source_meta.json"), meta)
    print("源片: %s" % meta["path"])
    print("时长: %.3f 秒  分辨率: %sx%s  帧率: %s  音轨: %s"
          % (meta["duration"], meta["width"], meta["height"], meta["fps"],
             meta["acodec"] or "无"))
    print("抽帧: %sfps → 预计 %d 帧" % (fps, meta["total_frames"]))
    print("★ 目标总时长 = %.3f 秒（这是唯一基准，每镜时长之和必须等于它）" % meta["duration"])
    return meta


def cmd_frames(work, video, fps=5, width=360):
    meta = read_json(wpath(work, "source_meta.json")) or probe_media(video)
    fdir = wpath(work, "frames")
    sdir = wpath(work, "frames", "small")
    os.makedirs(sdir, exist_ok=True)
    for f in os.listdir(fdir):
        if f.lower().endswith((".jpg", ".png")):
            os.remove(os.path.join(fdir, f))
    for f in os.listdir(sdir):
        os.remove(os.path.join(sdir, f))
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", video,
        "-vf", "fps=%s" % fps, "-q:v", "3", os.path.join(fdir, "f_%03d.jpg")])
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", video,
        "-vf", "fps=%s,scale=%d:-2" % (fps, width), "-q:v", "4",
        os.path.join(sdir, "f_%03d.jpg")])
    big = sorted(f for f in os.listdir(fdir) if f.endswith(".jpg"))
    small = sorted(f for f in os.listdir(sdir) if f.endswith(".jpg"))
    print("抽帧完成: 原图 %d 张 / 缩略图 %d 张" % (len(big), len(small)))
    print("帧号换算: 帧号 ≈ 秒 × %s + 1" % fps)
    over = [f for f in big if os.path.getsize(os.path.join(fdir, f)) > 2 * 1024 * 1024]
    if over:
        print("警告: %d 张原图 >2MiB，喂模型请用缩略图" % len(over))
    write_json(wpath(work, "frames_meta.json"),
               {"fps": fps, "count": len(big), "small_width": width})


# ---------------------------------------------------------------- S2 逐帧视觉分析

def model_cfg(mid):
    """读 ~/.workbuddy/models.json 取模型通道配置"""
    path = os.path.expanduser("~/.workbuddy/models.json")
    try:
        arr = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        die("读不到 models.json: %r" % e)
    for m in arr:
        if m.get("id") == mid:
            return m
    die("models.json 里没有模型 %s" % mid)


def model_chat(mid, content, max_tokens=1500, timeout=240):
    """直连模型 OpenAI 兼容端点（与易创平台 BASE 无关）"""
    cfg = model_cfg(mid)
    body = {"model": mid,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens,
            "temperature": 0.3}
    req = urllib.request.Request(
        cfg["url"], data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + cfg["apiKey"],
                 "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _escape_inner_quotes(s):
    """把字符串值里裸奔的英文双引号转义：靠"后一个非空字符是否为 , } ] :"判断这是
    真闭引号还是正文里的引号（模型写中文时常常不转义）。"""
    out, i, in_str, n = [], 0, False, len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and in_str and i + 1 < n:
            out.append(s[i:i + 2])
            i += 2
            continue
        if ch == '"':
            if not in_str:
                in_str = True
                out.append(ch)
            else:
                j = i + 1
                while j < n and s[j] in " \t\r\n":
                    j += 1
                nxt = s[j] if j < n else ""
                if nxt in (",", "}", "]", ":"):
                    in_str = False
                    out.append(ch)
                else:
                    out.append('\\"')
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _loads_loose(txt):
    """模型偶尔会在 JSON 字符串里塞未转义的英文双引号或尾逗号，逐级修复后再解析。
    返回 dict；修不好返回 None，由调用方决定是否重问。"""
    if not txt:
        return None
    cands = [txt]
    fixed = re.sub(r",\s*([}\]])", r"\1", txt)                 # 尾逗号
    cands.append(fixed)
    cands.append(fixed.replace("“", "「").replace("”", "」"))   # 中文引号误用
    cands.append(_escape_inner_quotes(fixed))                  # 值里裸奔的英文双引号
    cands.append(_escape_inner_quotes(
        fixed.replace("“", "「").replace("”", "」")))
    for c in cands:
        try:
            v = json.loads(c)
            if isinstance(v, dict):
                return v
        except Exception:
            continue
    return None


def vision_chat(work, images, prompt, model=None, max_tokens=1500, retries=2):
    """images: [(label, path)] —— 自动走缩略图；返回模型文本"""
    import base64
    models = ([model] if model else []) + [m for m in VISION_MODELS if m != model]
    content = []
    for label, p in images:
        if not os.path.exists(p):
            die("图片不存在: %s" % p)
        b64 = base64.b64encode(open(p, "rb").read()).decode()
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + b64}})
    content.append({"type": "text", "text": prompt})
    last = ""
    for m in models:
        for attempt in range(retries + 1):
            try:
                resp = model_chat(m, content, max_tokens)
                return resp["choices"][0]["message"]["content"].strip()
            except SystemExit:
                raise
            except Exception as e:
                last = repr(e)
    die("视觉模型全部失败: %s" % last)


def frame_files(work, small=True):
    d = wpath(work, "frames", "small") if small else wpath(work, "frames")
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".jpg"))


def frame_no(path):
    return int(os.path.basename(path).split("_")[1].split(".")[0])


def cmd_analyze(work, full=False, synth=False, batch=15, fps=5):
    meta = read_json(wpath(work, "source_meta.json"), {})
    fps = meta.get("sample_fps", fps)
    out = wpath(work, "frame_descriptions.json")
    files = frame_files(work)
    if not files:
        die("没有抽帧，先跑 frames")
    descs = read_json(out, []) or []

    if full or not descs:
        descs = []
        for i in range(0, len(files), batch):
            chunk = files[i:i + batch]
            imgs = [("帧%d (%.1fs)" % (frame_no(p), (frame_no(p) - 1) / fps), p) for p in chunk]
            prompt = (
                "这是同一段视频按顺序抽取的连续帧。逐帧描述，每帧一行，格式严格为：\n"
                "帧号|主体数量与身份|主体动作姿态|画面场景与道具|镜头景别与运动|画面内文字(没有写无)\n"
                "不复述拍摄意图，不写推测，只写看得见的事实。"
            )
            txt = vision_chat(work, imgs, prompt, max_tokens=2000)
            for line in txt.splitlines():
                line = line.strip()
                if "|" not in line:
                    continue
                parts = [x.strip() for x in line.split("|")]
                try:
                    n = int("".join(c for c in parts[0].split()[0] if c.isdigit()))
                except Exception:
                    continue
                descs.append({"t": round((n - 1) / fps, 2), "frame": n,
                              "d": " | ".join(parts[1:])})
            print("已分析 %d/%d 帧" % (min(i + batch, len(files)), len(files)))
        descs.sort(key=lambda x: x.get("frame", 0))
        write_json(out, descs)
    else:
        print("已有 %d 条逐帧描述，跳过（加 --full 强制重跑）" % len(descs))

    if synth or not os.path.exists(wpath(work, "synthesis.md")):
        lines = ["帧%.1fs: %s" % (d["t"], d["d"]) for d in descs]
        body = "\n".join(lines)
        prompt = (
            "下面是同一段视频的逐帧描述（按时间排序）。请输出严格两部分：\n\n"
            "## 脚本分析\n"
            "按时间顺序列出画面跳变点，每个跳变点写成：\n"
            "[起-止秒] 场景/主体/动作/景别 —— 一句话概括这一镜在演什么。\n"
            "最后统计：全片共几个可切分镜，总时长多少秒。\n\n"
            "## 整体叙述\n"
            "一段连贯的自然语言，讲清这段视频的完整故事：谁、在哪、做什么、情绪怎么走、"
            "画面节奏如何变化。不要分点，直接叙述，不超过 400 字。\n\n"
            "禁止编造画面里没有的内容。\n\n" + body
        )
        txt = vision_chat(work, [], prompt, max_tokens=3000)
        write_text(wpath(work, "synthesis.md"), txt)
        print("\n===== synthesis.md =====\n" + txt)
    else:
        print("已有 synthesis.md，跳过（加 --synth 强制重跑）")


# ---------------------------------------------------------------- S3 按时长切镜

def cmd_split(work, total=None, shots=None, plan=None, fps=5):
    meta = read_json(wpath(work, "source_meta.json"), {})
    fps = meta.get("sample_fps", fps)
    src_dur = float(total or meta.get("duration") or 0)
    if not src_dur:
        die("缺少源片时长，先跑 probe 或传 --total")

    if plan:
        # plan.json: [{"title":..,"dur":4,"role":true,"t_start":0,"t_end":4}, ...]
        plan_data = read_json(plan)
        if not plan_data:
            die("plan 文件为空: %s" % plan)
    else:
        if not shots:
            # 默认：按 4 秒一镜凑，最后一镜补足
            shots = max(1, int(round(src_dur / 4.0)))
        plan_data = None
        print("未提供 --plan，按 %d 镜等分 %.3f 秒（可在 shots.json 里手改 title/role/frames）"
              % (shots, src_dur))

    if plan_data:
        rows = plan_data
    else:
        base = int(src_dur // shots)
        durs = [base] * shots
        durs[-1] = int(round(src_dur - base * (shots - 1)))
        # 若末镜超 15 或低于 4，往前匀
        while durs[-1] > MAX_SHOT_DUR:
            durs[-1] -= 1
            durs[-2] += 1
        while durs[-1] < MIN_SHOT_DUR and shots > 1:
            durs[-2] -= 1
            durs[-1] += 1
        rows, t = [], 0
        for i, d in enumerate(durs):
            rows.append({"index": i + 1, "t_start": t, "t_end": t + d, "dur": d,
                         "title": "镜头%d" % (i + 1), "role": True})
            t += d

    # 补齐 frames（起/中/末）
    for r in rows:
        if not r.get("frames"):
            a = int(r["t_start"] * fps) + 1
            b = max(a, int(r["t_end"] * fps))
            mid = (a + b) // 2
            r["frames"] = sorted(set([a, mid, b]))
        r.setdefault("index", rows.index(r) + 1)

    s = sum(int(r["dur"]) for r in rows)
    write_json(wpath(work, "shots.json"), rows)
    for r in rows:
        print("镜%d %5.1f-%5.1fs 目标%2ds 帧%s %s%s"
              % (r["index"], r["t_start"], r["t_end"], r["dur"], r["frames"],
                 r["title"], "" if r.get("role", True) else "（无替换角色）"))
    # v2.0：生成总时长可以比源片长，只要提速倍率不超过上限即可压回。
    # 短源片（如 25 秒）按平台 4 秒下限切镜，必然超长，不能再判失败。
    ratio = (s / src_dur) if src_dur else 0.0
    if abs(s - src_dur) <= 0.5:
        verdict = "OK"
    elif s > src_dur and ratio <= MAX_SPEED + 1e-9:
        verdict = "OK（成片需提速 %.2fx 压回源片）" % ratio
    else:
        verdict = "★不一致，必须调整"
    print("\n总时长校验: %d 秒  vs 源片 %.3f 秒  %s" % (s, src_dur, verdict))
    bad = [r["index"] for r in rows if not (MIN_SHOT_DUR <= int(r["dur"]) <= MAX_SHOT_DUR)]
    if bad:
        print("★ 超出 4-15 秒硬限制的镜头: %s（不会落库）" % bad)
    if bad or (abs(s - src_dur) > 0.5 and not (s > src_dur and ratio <= MAX_SPEED + 1e-9)):
        sys.exit(2)


# ---------------------------------------------------------------- S4 三版候选 + 导演裁决

def cmd_playbook(work, ref_image=None, desc="", fps=None):
    """为每镜生成 judge/shotN/desc.txt（含参考图说明与抽帧路径）"""
    meta = read_json(wpath(work, "source_meta.json"), {})
    fps = fps or meta.get("sample_fps", 5)
    rows = read_json(wpath(work, "shots.json"))
    if not rows:
        die("缺少 shots.json，先跑 split")
    ref_image = os.path.abspath(ref_image) if ref_image else ""
    for r in rows:
        d = wpath(work, "judge", "shot%d" % r["index"])
        os.makedirs(d, exist_ok=True)
        imgs = []
        for n in r["frames"]:
            p = wpath(work, "frames", "small", "f_%03d.jpg" % n)
            p2 = wpath(work, "frames", "f_%03d.jpg" % n)
            imgs.append(p if os.path.exists(p) else p2)
        lines = [
            "镜头 %d：%s" % (r["index"], r["title"]),
            "原片时间码：%.1f - %.1f 秒（目标时长 %d 秒）" % (r["t_start"], r["t_end"], r["dur"]),
            "抽帧参考图：" + ", ".join(os.path.basename(p) for p in imgs),
            "抽帧绝对路径：" + ", ".join(os.path.abspath(p) for p in imgs),
        ]
        if ref_image:
            lines.append("角色替换参考图：" + ref_image)
        if desc:
            lines.append("替换说明：" + desc)
        lines.append("")
        lines.append("生成要求：这一镜必须复刻上述抽帧的画面内容、构图、景别、动作与节奏，"
                     "把需要替换的角色换成参考图中的人物；时长控制为 %d 秒。" % r["dur"])
        write_text(os.path.join(d, "desc.txt"), "\n".join(lines))
        shutil.copyfile(os.path.abspath(imgs[0]), os.path.join(d, "ref_%03d.jpg" % r["frames"][0])) \
            if os.path.exists(imgs[0]) else None
    print("已为 %d 镜生成 desc.txt → %s" % (len(rows), wpath(work, "judge")))


def cmd_playbook_run(work, models=None, only=None):
    """调用 judge_pipeline.py candidates + judge + review（每镜独立目录）"""
    rows = read_json(wpath(work, "shots.json")) or []
    idx = [int(x) for x in str(only).split(",")] if only else [r["index"] for r in rows]
    script = os.path.join(SCRIPT_DIR, "judge_pipeline.py")
    if not os.path.exists(script):
        die("缺少 judge_pipeline.py")
    env = dict(os.environ)
    env["RC_FRAME_DIR"] = os.path.abspath(wpath(work, "frames"))
    env["RC_WORK"] = os.path.abspath(work)   # 让 judge_pipeline 找到 replace_brief.md / ref.json
    for i in idx:
        row = next((r for r in rows if int(r["index"]) == i), None)
        sdir = wpath(work, "judge", "shot%d" % i)
        os.makedirs(sdir, exist_ok=True)
        if not os.path.exists(os.path.join(sdir, "desc.txt")):
            die("镜头 %d 缺少 desc.txt，先跑 playbook" % i)
        frames = ",".join(str(n) for n in (row or {}).get("frames", []))
        if not frames:
            die("镜头 %d 在 shots.json 里没有 frames" % i)
        print("\n===== 裁决 镜头 %d（帧 %s）=====" % (i, frames))
        args = [sys.executable, script, "run", sdir, os.path.join(sdir, "desc.txt"), frames]
        if models:
            args += ["--models", models]
        p = subprocess.run(args, text=True, encoding="utf-8", errors="replace", env=env)
        if p.returncode != 0:
            print("★ 镜头 %d 裁决失败，需重跑该镜（--only %d）" % (i, i))
    # 汇总：与已有 summary.json 合并，只覆盖本次跑的镜，避免 --only 单镜重跑把别的镜记录冲掉
    summary = {int(s["index"]): s for s in (read_json(wpath(work, "judge", "summary.json"), []) or [])
               if isinstance(s, dict) and "index" in s}
    for i in idx:
        fp = wpath(work, "judge", "shot%d" % i, "final_script.txt")
        summary[i] = {"index": i, "ok": os.path.exists(fp), "final_script": read_text(fp)}
    summary = [summary[k] for k in sorted(summary)]
    write_json(wpath(work, "judge", "summary.json"), summary)
    ok = [s for s in summary if s["ok"]]
    print("\n裁决完成 %d/%d 镜" % (len(ok), len(summary)))
    if len(ok) != len(summary):
        sys.exit(2)


# ---------------------------------------------------------------- S5 镜头语言去 AI 味扫描

DEAI_SCRIPT = os.path.join(SCRIPT_DIR, "deai.py")

# 去 AI 味改写规则（S6 用，与 deai.py 的 D 类一一对应）
DEAI_REWRITE_PROMPT = """你在做「镜头脚本去 AI 味」的最后一道工序。下面是同一镜头经过导演裁决、事实已确认无误的定稿，
以及一份机器扫描出的 AI 味清单。

【绝对不能做的事】
1. 不得新增原稿没有的任何事实：不添道具、不添人物、不添动作、不添天气、不添颜色。
2. 不得删除原稿已有的画面事实，只能合并同类项。
3. 不得改变时间码区间与顺序，不得改变每镜总时长。
4. 不得改变人物造型描述（发色、服装、材质、是否石雕）。
5. 不得加情绪词、心理词、比喻、氛围评价。情绪必须落在动作或表情上（嘴角上扬 / 视线停留 / 下颌微收）。
6. 不得加强运镜、不得加光效（光晕/丁达尔/圣光）、不得把一个主导运动拆成多个。

【必须做的事】
1. 删掉所有"不可拍"的内容（情绪、推测、评价、比喻、概念词）。
2. 一条时间码只保留「一个景别 + 一个主导运动 + 一个可拍动作」。
3. 环境与光线（背景/色温/色调/景深）只在该镜第一条写一次，后续只写变化。
4. 同一事实只说一遍；连续重复句合并为一条。
5. 长句短句混着写：动作句 5–12 字，环境句 15–25 字。禁止每条时间码都写成 景别+主体+动作+环境 的四件套。
6. 原片里是静止的镜头，写成一条并注明"机位固定无变化"，不要拆成多条复述。
7. 保留"按原片保留"这类标注（表示该处原片本身模糊/无信息）。

【输出格式】
只输出改写后的镜头脚本正文，第一行为「景别｜机位｜时长N秒」，其后每条一行「起s-止s：正文」。
不要输出解释、不要输出 Markdown 代码块、不要输出任何前后缀说明。

===== 导演定稿 =====
{script}

===== AI 味清单（逐条消除）=====
{directives}

===== 改写后 =====
"""


def cmd_deai(work, only=None, force=False, model=None, max_rounds=2, below=80):
    """S5 + S6：镜头语言去 AI 味（扫描 → 改写 → 复评）"""
    if not os.path.exists(DEAI_SCRIPT):
        die("缺少 scripts/deai.py")
    rows = read_json(wpath(work, "shots.json")) or []
    if not rows:
        die("缺少 shots.json")
    judge_dir = wpath(work, "judge")
    idx = [int(x) for x in str(only).split(",")] if only else [r["index"] for r in rows]

    # ---- 第一轮扫描
    print("===== S5 镜头语言去 AI 味扫描 =====")
    subprocess.run([sys.executable, DEAI_SCRIPT, "--shots", wpath(work, "shots.json"),
                    "--judge", judge_dir,
                    "--out", os.path.join(judge_dir, "deai_report.json")],
                   text=True, encoding="utf-8", errors="replace")

    report_p = os.path.join(judge_dir, "deai_report.json")
    report = read_json(report_p, {}) or {}
    shot_reps = {int(s["index"]): s for s in report.get("shots", [])}
    todo = [i for i in idx if shot_reps.get(i, {}).get("score", 100) < below]
    # v2.1 硬规则：S1（台词镜拆镜）/ P2（慢动作升格）即使总分过线也必须改——
    # 这两条不体现在分数上，但直接决定"口型对不上"和"动作假"
    HARD = {"S1", "P2"}
    hard = [i for i in idx
            if any(h.get("code") in HARD
                   for h in (shot_reps.get(i, {}).get("hits") or [])
                   + (shot_reps.get(i, {}).get("structure") or []))]
    if hard:
        print("\n★ 命中硬规则（%s）的镜头，无论分数一律改写：%s"
              % ("/".join(sorted(HARD)), hard))
    todo = sorted(set(todo) | set(hard))
    # --force 时 --only 指定的镜头一律改写（不只改不达标的），便于针对性打磨
    if force and only:
        todo = sorted(set(todo) | set(idx))

    if not todo:
        print("\n★ 全部镜头达标（≥%s），无需改写。" % below)
        return report
    if not force:
        print("\n★ 以下镜头低于 %s 分：%s" % (below, todo))
        print("  加 --force 执行 S6 改写（会覆盖 judge/shotN/final_script.txt，原件备份为 .pre-deai.txt）")
        return report

    # ---- 第二轮：逐镜改写
    print("\n===== S6 去 AI 味改写（目标镜 %s）=====" % todo)
    models = [model] if model else ["qwen4-max", "doubao-seed-2-0-pro", "qwen3.8-max"]
    changed = []
    for i in todo:
        fp = os.path.join(judge_dir, "shot%d" % i, "final_script.txt")
        src = read_text(fp).strip()
        if not src:
            print("✗ 镜头 %d 缺 final_script.txt，跳过" % i)
            continue
        directives = "\n".join("- " + d for d in shot_reps[i].get("rewrite_directives", [])) or "- 无"
        bak = os.path.join(judge_dir, "shot%d" % i, "final_script.pre-deai.txt")
        if not os.path.exists(bak):
            write_text(bak, src)
        prompt = DEAI_REWRITE_PROMPT.replace("{script}", src).replace("{directives}", directives)

        best, best_score = src, shot_reps[i].get("score", 0)
        for rnd in range(1, max_rounds + 1):
            out = None
            for m in models:
                try:
                    resp = model_chat(m, prompt, max_tokens=2000, timeout=300)
                    cand = (resp["choices"][0]["message"].get("content") or "").strip()
                    cand = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", cand).strip()
                    if cand and len(cand) > 60:
                        out = cand
                        break
                except Exception as e:
                    print("  · 模型 %s 失败: %r" % (m, e))
            if not out:
                break
            tmp = os.path.join(judge_dir, "shot%d" % i, "_deai_try.txt")
            write_text(tmp, out)
            import importlib
            if "deai" not in sys.modules:
                sys.path.insert(0, SCRIPT_DIR)
            deai = importlib.import_module("deai")
            rep = deai.scan_shot(i, shot_reps[i].get("title", ""), out)
            print("  第%d轮 %s → %d 分" % (rnd, m if out else "-", rep.score))
            if rep.score > best_score:
                best, best_score = out, rep.score
            if rep.score >= 80:
                break
            # 把残留问题塞回提示再改一轮
            prompt += ("\n\n【上一轮残留问题，必须全部消除】\n" +
                       "\n".join("- %s %s「%s」" % (h.code, h.name, h.text[:24])
                                 for h in (rep.hits + rep.structure)[:8]) +
                       "\n\n===== 再改一版 =====\n")

        if best != src:
            # 硬校验：时间码数量与总时长不得变化
            ok, why = _deai_guard(src, best, int(next(r for r in rows if int(r["index"]) == i)["dur"]))
            if ok:
                write_text(fp, best)
                changed.append(i)
                print("✓ 镜头 %d 已改写：%d → %d 分" % (i, shot_reps[i].get("score", 0), best_score))
            else:
                print("✗ 镜头 %d 改写被拦下：%s（保留原定稿）" % (i, why))
        else:
            print("· 镜头 %d 无更优版本，保留原定稿" % i)
    for i in todo:
        try:
            os.remove(os.path.join(judge_dir, "shot%d" % i, "_deai_try.txt"))
        except OSError:
            pass

    # ---- 复评
    print("\n===== S6 复评 =====")
    subprocess.run([sys.executable, DEAI_SCRIPT, "--shots", wpath(work, "shots.json"),
                    "--judge", judge_dir,
                    "--out", os.path.join(judge_dir, "deai_report.json")],
                   text=True, encoding="utf-8", errors="replace")
    print("\n改写镜头：%s" % (changed or "无"))
    return read_json(os.path.join(judge_dir, "deai_report.json"), {}) or {}


def _deai_guard(src, new, dur):
    """改写硬校验：时间码不越界、关键造型不得丢失、不得大幅删减画面信息"""
    problems = []
    tc_new = re.findall(r"\d+(?:\.\d+)?\s*s?\s*[-–~]\s*\d+(?:\.\d+)?", new)
    if not tc_new:
        problems.append("改写稿没有时间码")

    def span(lst):
        mx = 0.0
        for t in lst:
            m = re.search(r"(\d+(?:\.\d+)?)\s*s?\s*[-–~]\s*(\d+(?:\.\d+)?)", t)
            if m:
                mx = max(mx, float(m.group(2)))
        return mx

    if tc_new and span(tc_new) > dur + 0.35:
        problems.append("时间码超出镜长（%.1f > %d 秒）" % (span(tc_new), dur))

    # 关键造型词不得丢（丢了人就会走形）
    for kw in ["石雕", "大理石", "石质", "风衣", "西装", "卷发", "络腮胡"]:
        if src.count(kw) >= 1 and new.count(kw) == 0:
            problems.append("丢失关键造型描述：%s" % kw)

    # 不得过度压缩：低于原文 45% 说明在丢事实
    if len(new) < len(src) * 0.45:
        problems.append("压得过狠（%d → %d 字），有丢事实风险" % (len(src), len(new)))
    return (not problems), "; ".join(problems)


# ---------------------------------------------------------------- S5 汇总剧本（确认关卡）

def cmd_norm(work, only=None, dry=False, look=None):
    """S4.5 定稿清洗：删掉导演写进正文的制作说明（「替换为参考图…」「服装沿用原片」这类），
    并按 work/normalize.json 把造型措辞统一成一种写法。原件备份 .pre-norm.txt。
    v1.4：look=ref 时额外删掉服装描写（造型交还参考图）；look=src 保持原样。
    normalize.json：{"pairs": [["旧写法","新写法"], ...], "strip": ["正则", ...]}（两个键都可选）"""
    rows = read_json(wpath(work, "shots.json")) or []
    if not rows:
        die("缺少 shots.json")
    cfg = read_json(wpath(work, "normalize.json"), {}) or {}
    pairs = [(a, b) for a, b in (cfg.get("pairs") or []) if a]
    rx_pairs = [(re.compile(a), b) for a, b in (cfg.get("regex_pairs") or []) if a]
    strip = list(cfg.get("strip") or []) + [
        r"（替换为参考图[^）]*）", r"（替换后[^）]*）",
        r"（服装(?:鞋袜)?沿用原片[^）]*）", r"（镜头）",
    ]
    strip_rx = [re.compile(x) for x in strip]
    idx = [int(x) for x in str(only).split(",")] if only else [r["index"] for r in rows]
    look = look or get_look(work)
    changed_total = 0
    for i in idx:
        fp = wpath(work, "judge", "shot%d" % i, "final_script.txt")
        src = read_text(fp)
        if not src.strip():
            print("镜%d 缺定稿，跳过" % i)
            continue
        out = src
        for rx in strip_rx:
            out = rx.sub("", out)
        for rx, rep in rx_pairs:
            out = rx.sub(rep, out)
        for a, b in pairs:
            out = out.replace(a, b)
        # v1.4：look=ref 时删掉正文里的服装描写，把造型交还给参考图
        if look == "ref":
            out, hit = strip_wardrobe(out)
            if hit:
                print("镜%d 造型去文字化：%d 处服装描写 → 「%s」" % (i, hit, LOOK_TOKEN))
        out = re.sub(r"[ \t]+\n", "\n", out)
        if out == src:
            print("镜%d 无需清洗" % i)
            continue
        n = sum(1 for a, b in pairs if a in src) + sum(1 for rx in strip_rx if rx.search(src))
        print("镜%d 清洗 %d 处（%d → %d 字）" % (i, n, len(src), len(out)))
        changed_total += 1
        if not dry:
            bak = wpath(work, "judge", "shot%d" % i, "final_script.pre-norm.txt")
            if not os.path.exists(bak):
                write_text(bak, src)
            write_text(fp, out)
    print("完成：%d 镜被清洗%s" % (changed_total, "（dry-run，未写盘）" if dry else ""))


def _dialogue_block(work, index, role_name="", lang=None):
    """v2.2：把 dialogue.json 里属于该镜的台词，生成「原生发声」注入行。
    build（给用户过目）与 submit（真正写平台分镜）共用，保证两处口径一致。"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    lang = lang or ref.get("lang") or LANG_DEFAULT
    dlg = read_json(wpath(work, "dialogue.json"), []) or []
    token = "@图片1" if ref.get("referenceImageId") else (role_name or "@图片1")
    out = []
    for _i, _d in enumerate(dlg, 1):
        try:
            if int(_d.get("shot") or 0) != int(index):
                continue
        except Exception:
            continue
        _line = (_d.get(lang) or _d.get("text") or "").strip()
        if not _line:
            continue
        out.append("【本镜对白｜原生发声】%s在本镜内开口说话，用%s逐字说出这句台词：“%s”；"
                   "嘴唇开合与发音严格同步，说话时面部朝向镜头、口型完整可辨，整句在本镜内说完，"
                   "本镜不切镜、不打断；这句话只作为声音存在，画面内不得出现任何字幕、文字、"
                   "对白气泡或音波图形，也不得改写成其他语言或其他句子。"
                   % (token, _LANG_LABEL.get(lang, lang), _line))
    return out


def cmd_build(work, role_name="围裙女子", ref="摩西1", out_name="storyboard_final.txt"):
    rows = read_json(wpath(work, "shots.json"))
    if not rows:
        die("缺少 shots.json")
    meta = read_json(wpath(work, "source_meta.json"), {})
    texts = {}
    for r in rows:
        t = read_text(wpath(work, "judge", "shot%d" % r["index"], "final_script.txt")).strip()
        if not t:
            die("镜头 %d 缺少 final_script.txt，先跑 playbook-run" % r["index"])
        texts[r["index"]] = t

    total = sum(int(r["dur"]) for r in rows)
    out = []
    out.append("【小剧场复刻剧本】")
    out.append("复刻源片：%s（%.3f 秒 / %sx%s）"
               % (os.path.basename(meta.get("path", "")), meta.get("duration", 0),
                  meta.get("width"), meta.get("height")))
    _src = float(meta.get("duration") or total)
    _note = ("对齐源片" if abs(total - _src) <= 0.5 else
             "源片 %.3f 秒短于 %d 镜 × %d 秒下限，按最小合规时长成片"
             % (_src, len(rows), MIN_SHOT_DUR))
    out.append("目标时长：%d 秒（共 %d 镜，%s）" % (total, len(rows), _note))
    deai = read_json(wpath(work, "judge", "deai_report.json"), {}) or {}
    if deai:
        bad = [s for s in deai.get("shots", []) if s.get("score", 100) < 80]
        out.append("去 AI 味：总分 %s / 100%s"
                   % (deai.get("total", "-"),
                      "（未达标镜头：%s）" % ",".join("第%d场" % s["index"] for s in bad) if bad else ""))
    out.append("")
    out.append("## 人物表")
    refcfg = read_json(wpath(work, "ref.json"), {}) or {}
    chars_txt = read_text(wpath(work, "characters.md")).strip()
    if chars_txt:
        chars_txt = _apply_replace(chars_txt, _replace_names(work, role_name))
        out.extend(chars_txt.splitlines())
    else:
        _names = _replace_names(work, role_name)
        out.append("- @图片1（参考图 %s）：替换原片的 %s，发型、脸型、服饰以参考图为准"
                   % (refcfg.get("refName") or ref, "、".join(_names) or role_name))
    if get_look(work) == "ref" and refcfg.get("referenceImageId"):
        out.append("- 造型口径：**发型、脸型、五官、体型、服装鞋袜一律以参考图为准**；"
                   "正文不再重复服装描写，避免文字压过参考图。")
    if (refcfg.get("lang") or LANG_DEFAULT) == "en":
        # v2.0 海外线：画面必须干净，字幕只出 srt 文件，绝不烧进画面
        out.append("- 画面语言：全片画面内不得出现任何文字、字幕、招牌、标牌、水印；"
                   "人物对白为英语，只在音轨里，不落在画面上。")
    # v2.1：动作物理 + 说话镜不拆镜（口型对不上声音的两个根源）
    out.append("- 动作口径：真人实拍。每个动作写三拍——预备（重心下沉、支撑脚踩实、肌肉绷紧）"
               "→ 发力（接触点受力形变、身体前倾、反作用）→ 收势（惯性带出的跟随动作、"
               "衣摆与发丝滞后、尘土水花飞溅）；位移必须有来源与去处，"
               "禁止整体平移、漂浮感、慢动作升格、关节反折。")
    out.append("- 说话镜：有人物念台词的那一镜**单镜连续、不切镜**（不切屏幕、不切手部），"
               "时长 ≥ 台词时长 + 0.3 秒，台词在本镜内说完。")
    # v2.2：口型不再靠后期配音去贴——台词原文写进分镜，让模型生成视频时同步发声，口型与语音同源
    out.append("- 发声口径：有人物台词的镜头由模型**原生发声**（视频与语音同一次生成），"
               "说话时正脸可见、嘴唇开合与发音同步；台词只存在于音轨，画面内不得出现字幕或文字。")
    out.append("")

    # v2.2：dialogue.json 按 shot 归组，注入对应镜正文末尾
    dlg = read_json(wpath(work, "dialogue.json"), []) or []
    lang = (refcfg.get("lang") or LANG_DEFAULT)

    for r in rows:
        body = texts[r["index"]]
        # v1.3：按 ref.json 的 replace 列表做人物替换（支持多角色写多个），兼容旧的 role_name
        body = _apply_replace(body, _replace_names(work, role_name))
        body = body.replace("{{", "").replace("}}", "").replace("{", "").replace("}", "")
        out.append("### 第%d场｜%s｜原片 %.1f-%.1f 秒｜推荐时长 %d 秒"
                   % (r["index"], r["title"], r["t_start"], r["t_end"], r["dur"]))
        out.append(body)
        if r.get("role", True):
            out.extend(_dialogue_block(work, r["index"], role_name, lang))
        out.append("")

    # 不提交参考图时：人物表写中文名，正文不出现 @图片1（否则平台报「引用了不存在的参考图片」）
    has_ref = bool((read_json(wpath(work, "ref.json"), {}) or {}).get("referenceImageId"))
    if not has_ref:
        if not chars_txt:
            chars = []
            for name, txt in texts.items():
                for m in re.findall(r"石雕天使|石雕|男子[A-Z]|女子[A-Z]", txt):
                    if m not in chars:
                        chars.append(m)
            if not chars:
                chars = [role_name]
            head_line = "- " + "、".join(chars or [role_name]) + "：沿用原片造型，不做人物替换"
            for i, ln in enumerate(out):
                if ln.startswith("- @图片1"):
                    out[i] = head_line
                    break
        out = [ln.replace("@图片1", role_name) for ln in out]

    text = "\n".join(out)
    write_text(wpath(work, out_name), text)

    # 校验
    problems = []
    if "{" in text or "}" in text:
        problems.append("残留大括号占位符")
    if "@图片1@图片1" in text:
        problems.append("@图片1 重复")
    src_dur = float(meta.get("duration") or total)
    floor = MIN_SHOT_DUR * len(rows)
    if abs(total - src_dur) > 0.5 and total < floor - 0.5:
        problems.append("总时长 %d 与源片 %.3f 不一致（低于 %d 镜 × %d 秒的下限）"
                        % (total, src_dur, len(rows), MIN_SHOT_DUR))
    elif abs(total - src_dur) > 0.5:
        print("注：源片 %.3f 秒短于 %d 镜 × %d 秒下限，按 %.1f 秒成片（符合平台规则）"
              % (src_dur, len(rows), MIN_SHOT_DUR, total))
    # v2.2：台词必须写进定稿脚本，否则模型会自己编一句（实测生成了中文对白，口型对不上英语）
    for _i, _d in enumerate(dlg, 1):
        _line = (_d.get(lang) or _d.get("text") or "").strip()
        if not _line:
            continue
        _si = _d.get("shot")
        if not _si:
            problems.append("第%d条台词缺 shot 字段（不知道写进哪一镜）" % _i)
            continue
        try:
            _si = int(_si)
        except Exception:
            problems.append("第%d条台词 shot=%r 不是数字" % (_i, _d.get("shot")))
            continue
        if _si not in texts:
            problems.append("第%d条台词 shot=%d 不存在" % (_i, _si))
            continue
        if _line not in texts[_si]:
            problems.append("镜%d 定稿脚本里没有第%d条台词原文「%s」，模型会自己编对白"
                            % (_si, _i, _line[:42]))
        _words = len(re.findall(r"[A-Za-z']+", _line))
        _dur = int(next((r["dur"] for r in rows if int(r["index"]) == _si), 4))
        if lang == "en" and _words > _dur * 2.8:
            problems.append("镜%d 台词 %d 词，超过 %d 秒可容纳量（约 %d 词）"
                            % (_si, _words, _dur, int(_dur * 2.8)))
    print(text)
    print("\n" + "=" * 56)
    print("共 %d 镜 / 总时长 %d 秒 / 源片 %.3f 秒" % (len(rows), total, meta.get("duration") or 0))
    if problems:
        print("★ 自检问题: " + "; ".join(problems))
    print("★ 确认关卡：请把上面的剧本给用户确认，用户 OK 前不得执行 create/generate。")
    print("  产物: %s" % wpath(work, out_name))
    return text


# ---------------------------------------------------------------- S0.5 素材上传（源片 / 参考图）

def upload_material(work, path, name=None, timeout=600):
    """易创分片上传：init -> part -> complete。返回 materialId（int）。"""
    import uuid
    if not os.path.exists(path):
        die("文件不存在: %s" % path)
    name = name or os.path.basename(path)
    size = os.path.getsize(path)
    token = "Bearer " + jwt(work)

    r = api("POST", "/material/upload/init", work, {"name": name, "size": size}, timeout=120)
    if r.get("code") != 200:
        die("上传 init 失败: %s" % json.dumps(r, ensure_ascii=False)[:600])
    mid = (r.get("data") or {}).get("materialId")
    print("[init] materialId=%s name=%s size=%.2fMB" % (mid, name, size / 1048576.0))

    boundary = "----rc" + uuid.uuid4().hex
    head = (
        '--%s\r\nContent-Disposition: form-data; name="materialId"\r\n\r\n%s\r\n'
        '--%s\r\nContent-Disposition: form-data; name="partNumber"\r\n\r\n1\r\n'
        '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
        'Content-Type: application/octet-stream\r\n\r\n'
        % (boundary, mid, boundary, boundary, name)
    ).encode("utf-8")
    tail = ("\r\n--%s--\r\n" % boundary).encode("utf-8")
    with open(path, "rb") as f:
        content = f.read()
    req = urllib.request.Request(
        BASE + "/material/upload/part", data=head + content + tail, method="POST",
        headers={"Authorization": token,
                 "Content-Type": "multipart/form-data; boundary=%s" % boundary})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rp:
            part = json.loads(rp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        die("上传 part 失败: HTTP %s\n%s" % (e.code, e.read().decode("utf-8", "replace")[:800]))
    if part.get("code") != 200:
        die("上传 part 失败: %s" % json.dumps(part, ensure_ascii=False)[:600])
    print("[part] ok etag=%s" % ((part.get("data") or {}).get("etag")))

    done = api("POST", "/material/upload/complete", work, {"materialId": mid}, timeout=300)
    if done.get("code") != 200:
        die("上传 complete 失败: %s" % json.dumps(done, ensure_ascii=False)[:600])
    print("[complete] ok url=%s" % ((done.get("data") or {}).get("url", "")))
    return int(mid)


def cmd_upload(work, path, kind="video", name=None):
    """上传本地文件到易创素材库：kind=video 记到 source_meta，kind=ref 记到 ref.json"""
    mid = upload_material(work, path, name)
    if str(kind).lower() in ("ref", "image", "img", "参考图"):
        ref = read_json(wpath(work, "ref.json"), {}) or {}
        ref.update({"referenceImageId": mid,
                    "refName": os.path.basename(path),
                    "refPath": os.path.abspath(path)})
        write_json(wpath(work, "ref.json"), ref)
        print("参考图已登记 → ref.json（referenceImageId=%s）" % mid)
    else:
        meta = read_json(wpath(work, "source_meta.json"), {}) or {}
        meta["videoId"] = mid
        meta["materialName"] = os.path.basename(path)
        write_json(wpath(work, "source_meta.json"), meta)
        print("源片已登记 → source_meta.json（videoId=%s）" % mid)
    return mid


# ---------------------------------------------------------------- S0.6 人物替换登记

_FEMALE = ["女孩", "女子", "女人", "女生", "姑娘"]
_MALE = ["男孩", "男子", "男人", "男生"]
_COLOR_ALIAS = {
    "粉": ["粉", "粉色", "粉红"], "粉色": ["粉色", "粉", "粉红"], "粉红": ["粉红", "粉", "粉色"],
    "红": ["红", "红色"], "红色": ["红色", "红"],
    "白": ["白", "白色"], "白色": ["白色", "白"],
    "黑": ["黑", "黑色"], "黑色": ["黑色", "黑"],
    "蓝": ["蓝", "蓝色"], "蓝色": ["蓝色", "蓝"],
    "黄": ["黄", "黄色"], "黄色": ["黄色", "黄"],
    "绿": ["绿", "绿色"], "绿色": ["绿色", "绿"],
    "玫红": ["玫红", "玫"], "玫": ["玫", "玫红"],
}
_NAME_RE = re.compile(
    r"^(?P<wear>穿)?"
    r"(?P<color>粉色|粉红|玫红|红色|白色|黑色|蓝色|黄色|绿色|粉|红|白|黑|蓝|黄|绿)?"
    r"(?P<cloth>衣服|衣裳|上衣|外套|裙子|衣)?(?P<de>的)?"
    r"(?P<gender>小女孩|女孩|女子|女人|女生|姑娘|小男孩|男孩|男子|男人|男生|小伙子)?$")


def _name_variants(n):
    """按结构拆分后做受限组合，覆盖原片可能出现的写法。
    「粉色衣服的女孩」→ 粉衣女孩 / 粉色衣服女子 / 穿粉衣的女生 …（约 40 种，不含畸形叠加）"""
    n = (n or "").strip()
    if not n:
        return []
    m = _NAME_RE.match(n)
    if not m or not m.group("gender"):
        # 自由命名（摩西、阿香…）只做最小变体
        return sorted({n, n.replace("的", "")}, key=len, reverse=True)
    g = m.groupdict()
    color, cloth, gender = g["color"], g["cloth"], g["gender"]

    colors = list(_COLOR_ALIAS.get(color, [color])) if color else []
    cloths = []
    if cloth:
        cloths = [cloth, "衣" if cloth == "衣服" else "衣服"]

    pool = _FEMALE if gender in _FEMALE else (_MALE if gender in _MALE else [gender])
    genders = list(dict.fromkeys([gender] + [x for x in pool if x != gender][:4]))

    out = set()
    for c in (colors or [""]):
        for cl in (cloths or [""]):
            for de in ("", "的"):
                for ge in genders:
                    for we in ("", "穿"):
                        s = we + c + cl + de + ge
                        if len(s) >= 3:
                            out.add(s)
    out.add(n)
    return sorted(out, key=len, reverse=True)


def _replace_names(work, role_name=""):
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    names = [str(x) for x in (ref.get("replace") or [])]
    if role_name:
        names.append(role_name)
    return [x for x in dict.fromkeys(names) if x]


def _apply_replace(text, names, token="@图片1"):
    """把角色名及其变体统一替换成 @图片N，并清掉重复占位符"""
    cand = []
    for n in names:
        cand += _name_variants(n)
    for v in sorted(set(cand), key=len, reverse=True):
        if v and v != token:
            text = text.replace(v, token)
    for dup in ("%s%s" % (token, token), "%s %s" % (token, token), "%s  %s" % (token, token)):
        while dup in text:
            text = text.replace(dup, token)
    return text


def cmd_ref(work, image=None, replace=None, role_name=None, look=None):
    """登记人物替换：上传参考图（可选）+ 写入「原片角色 → @图片1」映射 + 造型口径"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    if image:
        assert_user_ref(image)
        mid = upload_material(work, image)
        ref.update({"referenceImageId": mid,
                    "refName": os.path.basename(image),
                    "refPath": os.path.abspath(image)})
    if not ref.get("referenceImageId"):
        die("没有参考图：先传 --image，或先跑 upload --kind ref")
    mapping = dict(ref.get("characterRefMapping") or {})
    added = []
    for n in ([x.strip() for x in str(replace).split(",")] if replace else []):
        if n:
            mapping[n] = 1
            added.append(n)
    if role_name:
        mapping.setdefault(role_name, 1)
        added.append(role_name)
    if not mapping:
        die('没有要替换的角色名：传 --replace "粉色衣服的女孩"')
    ref["characterRefMapping"] = mapping
    ref["replace"] = list(mapping.keys())
    if look:
        if look not in ("ref", "src"):
            die("--look 只能是 ref 或 src")
        ref["look"] = look
    ref.setdefault("look", LOOK_DEFAULT)
    write_json(wpath(work, "ref.json"), ref)
    _look_tip = ("造型全取参考图（含服装鞋袜），正文里的服装描写会被 norm 换成「%s」"
                 % LOOK_TOKEN) if ref["look"] == "ref" else "只换脸与发型，服装沿用原片"
    print("人物替换已登记：%s → @图片1（参考图 %s / id=%s）"
          % ("、".join(mapping.keys()), ref.get("refName"), ref.get("referenceImageId")))
    print("造型口径 look=%s：%s" % (ref["look"], _look_tip))
    print("提示：final_script 里出现这些名字（含 穿…的 / …女子 / 粉衣… 等变体）都会在 build 时并成 @图片1")
    return ref


# ---------------------------------------------------------------- S6 提交分镜与生成

def extract_task_id(resp):
    data = resp.get("data") or {}
    return (data.get("taskId") or data.get("id")
            or (data.get("videoReplica") or {}).get("taskId") or resp.get("taskId"))


def cmd_create(work, video_mid=None, ref_mid=None, name="小剧场复刻",
               model=None, ratio="720x1280"):
    """建复刻任务。video_mid 是输入视频的素材 id（字段名 videoId）；
    不传则用 `upload --kind video` 记在 source_meta.json 里的 videoId。
    参考图在建任务期不收，改由 submit 阶段通过 referenceImageIds + characterRefMapping 传入。

    v2.0 修复：--model 必须落进 ref.json.genModel，否则 submit 读不到，
    `create --model doubao-seedance-2-5` 会静默退回 DEFAULT_GEN_MODEL。"""
    if not video_mid:
        video_mid = (read_json(wpath(work, "source_meta.json"), {}) or {}).get("videoId")
    if not video_mid:
        die("缺少源片素材 id：先跑 `upload <work> <源片> --kind video`，或传 --video")
    _ref = read_json(wpath(work, "ref.json"), {}) or {}
    if not ref_mid:
        ref_mid = _ref.get("referenceImageId")
    # 模型口径：显式 --model > ref.json 已登记 > 默认 mini
    model = model or _ref.get("genModel") or DEFAULT_GEN_MODEL
    _ref["genModel"] = model
    body = {
        "taskName": name,
        "mode": "replica",
        "videoId": int(video_mid),
        "textModel": TEXT_MODELS[0],
        "transcriptModel": TRANSCRIPT_MODELS[0],
        "visionModel": PLATFORM_TEXT_MODELS[0],
        "resolution": "720p",
        "ratio": "9:16",
    }
    write_json(wpath(work, "create_body.json"), body)
    if ref_mid:
        # v1.4.1 修复：create 只补参考图 id，不能覆盖已登记的映射/造型口径
        _ref["referenceImageId"] = int(ref_mid)
    write_json(wpath(work, "ref.json"), _ref)
    resp = api("POST", "/tool/video-replica", work, body, timeout=120)
    tid = extract_task_id(resp)
    write_json(wpath(work, "create_resp.json"), resp)
    write_json(wpath(work, "task.json"), {"taskId": tid, "name": name, "model": model})
    print("任务已创建 taskId=%s" % tid)
    return tid


def get_task(work):
    t = read_json(wpath(work, "task.json"), {})
    tid = t.get("taskId")
    if not tid:
        die("缺少 task.json，先跑 create")
    return tid


def cmd_poll(work, targets=None, interval=10, timeout=1800):
    tid = get_task(work)
    targets = set((targets or "awaiting_storyboard,failed,cancelled").split(","))
    start = time.time()
    while True:
        resp = api("GET", "/task/%s" % tid, work, timeout=60)
        write_json(wpath(work, "task.json"), resp.get("data") or resp)
        data = resp.get("data") or {}
        status = data.get("status") or ""
        shots = data.get("shots") or data.get("storyboards") or []
        print("[%4ds] status=%s shots=%d" % (time.time() - start, status, len(shots)))
        if status in targets:
            print("到达目标状态: %s" % status)
            return status
        if status in ("completed", "success", "failed", "cancelled"):
            print("终态: %s" % status)
            return status
        if time.time() - start > timeout:
            die("轮询超时（%ds），最后状态 %s" % (timeout, status))
        time.sleep(interval)


def cmd_submit(work, role_name="围裙女子"):
    tid = get_task(work)
    rows = read_json(wpath(work, "shots.json")) or []
    if not rows:
        die("缺少 shots.json")
    ref = read_json(wpath(work, "ref.json"), {})
    ref_ids = [ref["referenceImageId"]] if ref.get("referenceImageId") else []
    mapping = (ref.get("characterRefMapping")
               or ({n: 1 for n in _replace_names(work, role_name)} if ref_ids else {}))
    gen_model = ref.get("genModel") or DEFAULT_GEN_MODEL
    shots = []
    for r in rows:
        body = read_text(wpath(work, "judge", "shot%d" % r["index"], "final_script.txt")).strip()
        if not body:
            die("镜头 %d 缺少定稿脚本" % r["index"])
        # v2.2：台词必须随分镜一起提交，模型才会原生按台词发声（否则自己编一句中文）
        if "【本镜对白" not in body:
            blk = _dialogue_block(work, r["index"], role_name)
            if blk:
                body = body + "\n" + "\n".join(blk)
        body = _apply_replace(body, _replace_names(work, role_name))
        shots.append({
            "shotIndex": r["index"],
            "durationSec": int(r["dur"]),
            "script": body,
            "title": r["title"],
            "model": gen_model,
        })
    body = {"shots": shots}
    # planVersion 必填且 ≥1，取任务当前版本（乐观锁）；未初始化时用 1
    st = read_json(wpath(work, "task.json"), {})
    vr = (st.get("videoReplica") or {}) if isinstance(st.get("videoReplica"), dict) else {}
    body["planVersion"] = max(1, int(vr.get("planVersion") or 1))
    if ref_ids:
        # 参考图走独立端点先落库（顺序即 @图片N 编号），再写分镜
        r1 = api("PUT", "/tool/video-replica/%s/references" % tid, work,
                 {"referenceImageIds": ref_ids, "characterRefMapping": mapping}, timeout=120)
        write_json(wpath(work, "refs_resp.json"), r1)
        print("参考图已落库: %s -> %s" % (ref_ids, r1.get("code")))
    resp = api("PUT", "/tool/video-replica/%s/shots" % tid, work, body, timeout=180)
    write_json(wpath(work, "submit_resp.json"), resp)
    print("已提交 %d 镜分镜（参考图 %s，映射 %s）" % (len(shots), ref_ids, mapping))
    return resp


def cmd_storyboard(work, role_name="围裙女子", model=None):
    """段2·开始分镜：提交完整剧本 + 有序参考图列表，派发分镜（产出新方案版本）。
    shots 表在此之后才存在，随后用 force 覆盖时长。"""
    tid = get_task(work)
    script = read_text(wpath(work, "storyboard_final.txt")).strip()
    if not script:
        die("缺少 storyboard_final.txt，先跑 build")
    ref = read_json(wpath(work, "ref.json"), {})
    ref_ids = [ref["referenceImageId"]] if ref.get("referenceImageId") else []
    body = {
        "script": script,
        "resolution": "720p",
        "ratio": "9:16",
        "storyboardModel": model or ref.get("genModel") or DEFAULT_GEN_MODEL,
    }
    if ref_ids:
        body["referenceImageIds"] = ref_ids
        body["characterRefMapping"] = (ref.get("characterRefMapping")
                                       or {n: 1 for n in _replace_names(work, role_name)}
                                       or {role_name: 1})
    resp = api("POST", "/tool/video-replica/%s/storyboard" % tid, work, body, timeout=300)
    write_json(wpath(work, "storyboard_resp.json"), resp)
    print("已派发分镜: code=%s msg=%s" % (resp.get("code"), resp.get("msg")))
    return resp


def cmd_force(work, role_name="围裙女子"):
    """用 shots.json 的目标时长强制重写分镜表（对抗平台自动切分）"""
    resp = cmd_submit(work, role_name)
    rows = read_json(wpath(work, "shots.json"))
    print("已强制改回时长: %s（合计 %d 秒）"
          % ([r["dur"] for r in rows], sum(r["dur"] for r in rows)))
    return resp


def cmd_generate(work, indexes=None, model=None):
    tid = get_task(work)
    t = read_json(wpath(work, "task.json"), {})
    vr = t.get("videoReplica") or {}
    pv = int(vr.get("planVersion") or 1)
    cur = vr.get("shots") or []
    body = {
        "resolution": "720p",
        "ratio": "9:16",
        "planVersion": pv,
    }
    # shots 会整份替换当前版本的分镜行：原样回传平台切好的表，避免丢 RT 参数
    body["shots"] = [{
        "shotIndex": s["shotIndex"],
        "durationSec": int(s["durationSec"]),
        "title": s.get("title") or "",
        "model": model or s.get("model") or DEFAULT_GEN_MODEL,
        "script": s.get("script") or "",
    } for s in cur]
    idx = ([int(x) for x in str(indexes).split(",")] if indexes
           else [s["shotIndex"] for s in cur])
    body["generateShotIndexes"] = idx
    resp = api("POST", "/tool/video-replica/%s/generate" % tid, work, body, timeout=180)
    write_json(wpath(work, "generate_resp.json"), resp)
    print("已触发生成 planVersion=%d 镜头=%s code=%s" % (pv, idx, resp.get("code")))
    return resp


def cmd_retry(work, index, model=None):
    print("单镜重试 镜头 %s" % index)
    return cmd_generate(work, indexes=str(index), model=model)


# ---------------------------------------------------------------- S7 采用 / 保存 / 下载 / 拼接

def _latest_outputs(work):
    """从 task.json 取最新产出，按 shot_index 归组，每镜取最后一条（最新生成的）。"""
    d = read_json(wpath(work, "task.json"), {}) or {}
    pv = int((d.get("videoReplica") or {}).get("planVersion") or 1)
    by_shot = {}
    for o in (d.get("outputs") or []):
        p = o.get("params") or {}
        si = p.get("shot_index") or o.get("shotIndex")
        if si is None:
            continue
        by_shot.setdefault(int(si), []).append(o)
    latest = {}
    for si, lst in by_shot.items():
        latest[si] = lst[-1]
    return pv, latest


def cmd_adopt(work, indexes=None):
    """PUT /outputs/adopt：items=[{shotIndex, outputId}]，必须带 planVersion。"""
    tid = get_task(work)
    pv, latest = _latest_outputs(work)
    want = ([int(x) for x in str(indexes).split(",")] if indexes else sorted(latest))
    items = []
    for si in want:
        o = latest.get(si)
        if not o:
            print("★ 镜头 %d 无产出，跳过" % si)
            continue
        items.append({"shotIndex": si, "outputId": int(o["outputId"])})
    if not items:
        die("没有可采用的产出")
    resp = api("PUT", "/tool/video-replica/%s/outputs/adopt" % tid, work,
               {"planVersion": pv, "items": items}, timeout=180)
    write_json(wpath(work, "adopt_resp.json"), resp)
    write_json(wpath(work, "adopt_map.json"), {str(i["shotIndex"]): i["outputId"] for i in items})
    print("已采用 %d 镜: %s" % (len(items), items))
    return resp


def cmd_save(work, prefix="小剧场复刻", indexes=None):
    """POST /outputs/save：按采用结果批量保存到素材库，取 data.updated 建映射。"""
    tid = get_task(work)
    _, latest = _latest_outputs(work)
    amap = read_json(wpath(work, "adopt_map.json"), {}) or {}
    want = ([int(x) for x in str(indexes).split(",")] if indexes
            else [int(k) for k in amap] or sorted(latest))
    oids = []
    for si in want:
        oid = amap.get(str(si)) or (latest.get(si) or {}).get("outputId")
        if oid:
            oids.append(int(oid))
    if not oids:
        die("没有可保存的产出")
    body = {"outputIds": oids, "namePrefix": prefix}
    resp = api("POST", "/tool/video-replica/%s/outputs/save" % tid, work, body, timeout=300)
    write_json(wpath(work, "save_resp.json"), resp)
    # 响应结构：data.saved=[{outputId,materialId,name}]（首次保存）；
    # 已保存过的会进 data.updated，未变的进 data.skipped。三处都收。
    data = resp.get("data") or {}
    matmap = {}
    for key in ("saved", "updated"):
        v = data.get(key) or []
        if isinstance(v, dict):
            v = [{"outputId": k, "materialId": val} for k, val in v.items()]
        for it in v:
            oid = it.get("outputId") or it.get("id")
            mid = it.get("materialId")
            if oid and mid:
                matmap[str(oid)] = str(mid)
    write_json(wpath(work, "matmap.json"), matmap)
    print("保存 %d 条产出，outputId→materialId 共 %d 条" % (len(oids), len(matmap)))
    for si in sorted(want):
        oid = amap.get(str(si))
        print("  镜%d output=%s → material=%s" % (si, oid, matmap.get(str(oid))))
    if not matmap:
        print("★ 未解析到映射，请检查 save_resp.json 的 data.updated 结构")
    return matmap


def cmd_material(work, out_dir="segments"):
    matmap = read_json(wpath(work, "matmap.json"), {}) or {}
    amap = read_json(wpath(work, "adopt_map.json"), {}) or {}
    # 优先按「镜号 → 采用 outputId → materialId」对齐，保证 shot1.mp4 就是第 1 镜
    pairs = []
    if amap and matmap:
        for si in sorted(int(k) for k in amap):
            oid = str(amap[str(si)])
            mid = matmap.get(oid)
            if mid:
                pairs.append((si, str(mid)))
    if not pairs:
        pairs = [(i, str(m)) for i, m in enumerate(matmap.values(), 1)]
    if not pairs:
        die("没有 materialId，先跑 save")

    d = wpath(work, out_dir)
    os.makedirs(d, exist_ok=True)
    got = []
    for si, mid in pairs:
        info = api("GET", "/material/%s" % mid, work, timeout=60)
        md = info.get("data") or info
        url = (md.get("repository") or md.get("url") or md.get("fileUrl")
               or md.get("path") or md.get("sourceUrl"))
        if not url:
            print("★ materialId %s 无直链: %s" % (mid, json.dumps(md, ensure_ascii=False)[:300]))
            continue
        fp = os.path.join(d, "shot%d.mp4" % si)
        print("下载 镜%d ← %s" % (si, url[:120]))
        raw = api("GET", url, work, timeout=300, raw=True)
        with open(fp, "wb") as f:
            f.write(raw)
        m = probe_media(fp)
        got.append({"index": si, "materialId": mid, "file": fp,
                    "duration": m["duration"], "size": os.path.getsize(fp)})
        print("  → %s  %.2f 秒  %.1fMB" % (fp, m["duration"], os.path.getsize(fp) / 1048576))
    # 增量下载时按分镜下标合并（重出单镜只下载 1 段，不能把整张表覆盖成 1 段）
    seg_path = wpath(work, "segments.json")
    merged = {int(s.get("index") or 0): s
              for s in (read_json(seg_path, []) or []) if isinstance(s, dict)}
    for g in got:
        merged[int(g["index"])] = g
    segs_out = [merged[k] for k in sorted(merged)]
    write_json(seg_path, segs_out)
    total = sum(g["duration"] for g in got)
    print("\n共下载 %d 段，合计 %.3f 秒（表内 %d 段 / %.3f 秒）"
          % (len(got), total, len(segs_out), sum(s["duration"] for s in segs_out)))
    return got


def _snap_speed(speed):
    """把任意倍率吸附到 SPEED_STEPS 上：落在某档 ±0.01 内直接归该档（吃掉
    "27.61/25.101=1.0999996" 这类浮点误差），其余向下取，保证不比所需更快。"""
    speed = float(speed)
    for s in reversed(SPEED_STEPS):
        if speed >= s - 0.01:
            return s
    return SPEED_STEPS[0]


def cmd_concat(work, out, segments=None, speed=1.0, trim_static=True,
               target=None, fps_out=None, max_trim=0.40):
    """S9 拼接。v1.5：倍率吸附到固定刻度（上限 1.20），提速后统一输出 30fps CFR；
    给了 --target（源片时长）就按"削减后总时长 ÷ 目标"反算倍率，不再手拍。
    trim_static=True 时先按帧差削掉每段首尾静止帧（每段最多 max_trim 秒）。"""
    segs = read_json(wpath(work, segments or "segments.json"), []) or []
    if len(segs) < 2:
        die("分段不足 2 个，先跑 material")
    meta = read_json(wpath(work, "source_meta.json"), {}) or {}
    target = float(target) if target else None
    use = segs
    if trim_static:
        # v2.2：有台词的镜不能削首尾——话音可能正好起在 0.1 秒，削帧会把首字切掉
        speech = set()
        for d in (read_json(wpath(work, "dialogue.json"), []) or []):
            try:
                if d.get("shot"):
                    speech.add(int(d["shot"]))
            except Exception:
                pass
        use = _trim_static_edges(segs, max_trim=max_trim, protect=speech)
    raw_total = sum(float(s.get("duration") or 0) for s in use)

    want = float(speed or 1.0)
    if target:
        want = raw_total / target
        print("拼接总时长 %.3f 秒 ÷ 目标 %.3f 秒 = 需要 %.3f 倍" % (raw_total, target, want))
    speed = _snap_speed(want)
    if abs(speed - want) > 0.001:
        print("倍率吸附到刻度 %.2f（原算 %.3f）" % (speed, want))
    if speed < 1.0 - 1e-9 or speed > MAX_SPEED + 1e-9:
        die("倍率必须在 1.00–%.2f 之间" % MAX_SPEED)
    fps_out = int(fps_out or (OUT_FPS if speed > 1.0 + 1e-9 else 24))

    lst = wpath(work, "concat_list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for s in use:
            f.write("file '%s'\n" % os.path.abspath(s["file"]).replace("\\", "/"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    has_a = bool(probe_media(use[0]["file"]).get("has_audio"))
    base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst]
    if abs(speed - 1.0) > 1e-6:
        if has_a:
            # apad + -shortest：CFR 取整会让视频比音频长几十毫秒，用静音补齐尾部，
            # 避免音画时长差超过 1 帧（stable 闸门③）
            fc = ("[0:v]setpts=PTS/%.6f,fps=%d[v];[0:a]atempo=%.6f,apad[a]"
                  % (speed, fps_out, speed))
            base += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-shortest"]
        else:
            base += ["-vf", "setpts=PTS/%.6f,fps=%d" % (speed, fps_out)]
        base += ["-r", str(fps_out), "-fps_mode", "cfr"]
    base += ["-c:v", "libx264", "-crf", "20", "-preset", "medium",
             "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    sh(base)
    m = probe_media(out)
    print("成片: %s" % os.path.abspath(out))
    print("时长 %.3f 秒 / %sx%s @%sfps / 音轨 %s / %.1fMB / 提速 %.2fx"
          % (m["duration"], m["width"], m["height"], m.get("fps") or fps_out,
             m["acodec"] or "无", os.path.getsize(out) / 1048576, speed))
    if target:
        print("与目标差: %+.3f 秒 %s" % (m["duration"] - target,
                                       "OK" if abs(m["duration"] - target) <= 0.5 else "★超出 0.5 秒"))
    return m


def _trim_static_edges(segs, max_trim=0.40, diff_th=0.010, protect=()):
    """按帧差削掉每段首尾的静止帧：AI 生成片常在动作前留 0.2–0.5 秒微动。
    只在 ffmpeg 能读出帧差时生效，失败就原样返回，不阻塞拼接。
    protect 里的镜号整段不削（有台词的镜削了会切掉话音首尾）。"""
    out = []
    for s in segs:
        if int(s.get("index") or 0) in protect:
            print("镜%s 有台词，跳过削帧（避免切掉话音首尾）" % s.get("index"))
            out.append(s)
            continue
        src = s["file"]
        try:
            p = subprocess.run(["ffmpeg", "-i", src, "-vf",
                                "select='gt(scene,%.3f)',showinfo" % diff_th,
                                "-f", "null", "-"],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            stamp = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", p.stderr or "")]
            if stamp:
                head = max(0.0, min(stamp[0], max_trim))
                tail = max(0.0, min(float(s["duration"]) - stamp[-1], max_trim))
            else:
                head = tail = 0.0
        except Exception:
            head = tail = 0.0
        if head <= 0.02 and tail <= 0.02:
            out.append(s)
            continue
        dst = os.path.join(os.path.dirname(os.path.abspath(src)),
                           "trim_%s" % os.path.basename(src))
        dur = float(s["duration"]) - head - tail
        sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.3f" % head, "-i", src,
            "-t", "%.3f" % dur, "-c:v", "libx264", "-crf", "20", "-preset", "fast",
            "-c:a", "aac", "-b:a", "128k", dst])
        out.append(dict(s, file=dst, duration=dur))
        print("镜%s 削首尾 %.2f+%.2f 秒 → %.3f 秒" % (s.get("index"), head, tail, dur))
    return out


def cmd_audit(work, video=None, ref_image=None, model=None):
    """v1.4 成片验收闸门：逐镜取证 → 造型是否按参考图 + 场景是否串场。
    这是把"像不像、连不连贯"从主观感觉变成可失败检查的地方，换片子照样跑。"""
    import base64  # noqa: F401  (vision_chat 内部用)
    rows = read_json(wpath(work, "shots.json"), []) or []
    segs = read_json(wpath(work, "segments.json"), []) or []
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    tmp = wpath(work, "_diag", "audit")
    os.makedirs(tmp, exist_ok=True)
    pairs = []
    if segs:
        for s in segs:
            dur = float(s.get("duration") or 0)
            fp = os.path.join(tmp, "a_shot%s.jpg" % s["index"])
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.2f" % (dur * 0.55),
                "-i", s["file"], "-frames:v", "1", "-vf", "scale=480:-1", fp])
            pairs.append((s["index"], fp))
    elif video and rows:
        for r in rows:
            t = (float(r["t_start"]) + float(r["t_end"])) / 2
            fp = os.path.join(tmp, "a_shot%s.jpg" % r["index"])
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.2f" % t,
                "-i", video, "-frames:v", "1", "-vf", "scale=480:-1", fp])
            pairs.append((r["index"], fp))
    else:
        die("没有分段也没有 video：先跑 material，或传 --video")

    rp = ref_image or ref.get("refPath")
    has_ref = bool(rp and os.path.exists(rp))
    imgs = [("参考图（用户提供的角色图）", rp)] if has_ref else []
    imgs += [("镜%d" % i, fp) for i, fp in pairs]

    ask = """这是同一条竖屏短剧按时间顺序的 %d 个镜头截图%s。只描述你看到的画面，不推测。
请严格输出一个 JSON，不要任何解释文字，格式：
{"shots":[{"index":1,"scene":"一句话写清空间：室内/室外、地面材质、背后有什么","wardrobe":"上衣/下装/鞋袜的颜色款式","char_same":true,"onscreen_text":false,"text_kind":"none","text_readable":null}],
 "scene_chain":[{"from":1,"to":2,"same_place":true,"why":"依据什么判断"}],
 "wardrobe_match_ref":true,
 "problems":["只用一句话写最严重的问题"]}
规则：char_same = 这一镜的人与上一镜是否同一个角色（长相）；same_place = 相邻两镜是否同一地点；
如果画面主体是屏幕/全息屏/监视器/照片里的内容，只描述屏幕外的真实空间与真人，屏内画面不算场景、屏内的人不算本镜人物；
wardrobe_match_ref 只在给了参考图时判断（成片里的人穿的是否就是参考图里那套），没给就写 null。
onscreen_text = 画面里是否有任何可读文字（字幕、招牌、标签、水印、界面字、报纸/书页印刷字），有就 true。
text_kind 只在 onscreen_text=true 时填，取其一：subtitle（字幕/台词字）| mark（水印台标logo）| ui（屏幕界面字）| prop（报纸、书页、包装等实物道具上的印刷字）| other。
text_readable 也只在 onscreen_text=true 时填：能不能读出具体内容——能辨认出具体的字/词/数字/图标文字就是 true；只是模糊的刻度线、短竖条、点阵、光斑、噪点、看不出字形就是 false。屏幕上只有抽象刻度或看不出字形的短竖条时，onscreen_text 写 true、text_kind 写 ui、text_readable 写 false。
场景一旦从室外变成室内、或从草地变成走廊/河边/办公室，same_place 必须为 false。""" % (len(pairs), "（第 1 张是参考图）" if has_ref else "")

    txt = vision_chat(work, imgs, ask, model=model or "qwen4-max", max_tokens=2000)
    data = None
    for attempt in (1, 2):
        m = re.search(r"\{[\s\S]*\}", txt or "")
        if m:
            data = _loads_loose(m.group(0))
            if isinstance(data, dict):
                break
        if attempt == 2:
            print("★ 验收模型没有返回可解析的 JSON，原文：\n%s" % (txt or "")[:800])
            sys.exit(2)
        # 第二次收紧输出要求：字符串内不许用英文双引号、不许尾逗号
        txt = vision_chat(work, imgs, ask + "\n\n再次强调：只输出一个 JSON 对象，"
                          "字符串内不要出现英文双引号（要引用就用「」），不要尾逗号，"
                          "不要解释文字。", model=model or "qwen4-max", max_tokens=2000)
    write_json(wpath(work, "audit.json"), data)

    print("\n镜 | 场景 | 服装 | 同一角色 | 画面文字")
    for s in data.get("shots", []):
        if s.get("onscreen_text") is True:
            tinfo = "%s/%s" % (s.get("text_kind") or "未分类",
                               "可读" if s.get("text_readable") is True else
                               ("不可读" if s.get("text_readable") is False else "未判"))
        else:
            tinfo = "无"
        print("%2s | %s | %s | %s | %s" % (s.get("index"), s.get("scene", "")[:26],
                                           s.get("wardrobe", "")[:20], s.get("char_same"), tinfo))
    bad, warns = [], []
    # v1.4.1：shots.json 里声明了 space 时，换景是剧本设计（如 墓地→铁门→楼梯→走廊），
    # 只为「声明同一空间却被拍成两个地方」判失败；没声明就维持原来的严格判定。
    space = {int(r.get("index") or 0): (r.get("space") or "").strip() for r in rows}
    by_idx = {int(r.get("index") or 0): r for r in rows}
    for c in data.get("scene_chain", []):
        if c.get("same_place") is False:
            a, b = int(c.get("from") or 0), int(c.get("to") or 0)
            sa, sb = space.get(a), space.get(b)
            if sa and sb and sa != sb:
                print("  · 镜%d→镜%d 换景（%s → %s），剧本声明内，不计失败" % (a, b, sa, sb))
                continue
            scenes = {int(x.get("index") or 0): str(x.get("scene") or "") for x in data.get("shots", [])}
            blob = scenes.get(a, "") + scenes.get(b, "") + str(c.get("why") or "")
            if sa and sa == sb and any(k in blob for k in ("屏", "界面", "全息", "监视器", "投影", "显示")):
                warns.append("镜%d→镜%d 视觉判换景，但剧本声明同为「%s」且画面含屏幕/全息，按警告记"
                             % (a, b, sa))
                continue
            bad.append("镜%s→镜%s 场景不连贯：%s" % (a, b, c.get("why", "")))
    for s in data.get("shots", []):
        # 无人物镜头（剧本 role=false 或自分镜描述即"无人物/仅手部"）不判人物一致性
        idx = int(s.get("index") or 0)
        has_role = bool((by_idx.get(idx) or {}).get("role", True))
        wd = str(s.get("wardrobe") or "")
        no_person = (not has_role) or any(
            k in wd for k in ("无人物", "无人", "手部", "无服装", "无正脸", "看不清"))
        if s.get("char_same") is False and not no_person:
            sc = str(s.get("scene") or "")
            if any(k in sc for k in ("屏", "界面", "全息", "监视器", "投影")):
                warns.append("镜%s 视觉判人物不一致，但画面主体含屏幕/全息，按警告记" % s.get("index"))
            else:
                bad.append("镜%s 人物不一致" % s.get("index"))
        # v1.5 海外线：画面里不许出现字幕/水印/界面字（字幕另出 SRT，平台也不吃烧字画面）
        # 报纸、书页、包装这类实物道具上的印刷字按"警告"记，不判失败：
        # 客户要的是"画面不许有字幕"，道具字属场景真实感，删干净反而假。
        if s.get("onscreen_text") is True:
            kind = str(s.get("text_kind") or "").strip().lower()
            readable = s.get("text_readable")
            if kind in ("prop", "other", ""):
                warns.append("镜%s 道具/其他印刷字（%s），非字幕水印，按警告记"
                             % (s.get("index"), kind or "未分类"))
            elif kind == "ui" and readable is False:
                # v2.2.1：屏内只有模糊刻度/短竖条、读不出字形，不构成"界面字字幕"，
                # 按警告记（海外线要的是没有可读文字，不是把屏擦成白板）
                warns.append("镜%s 仅屏内模糊刻度/竖条，读不出文字，按警告记" % s.get("index"))
            else:
                extra = "（可读出内容）" if readable is True else ""
                bad.append("镜%s 画面内出现%s%s，海外线要求零字幕零水印"
                           % (s.get("index"), {"subtitle": "字幕字", "mark": "水印/台标",
                                               "ui": "屏幕界面字"}.get(kind, kind), extra))
    if has_ref and data.get("wardrobe_match_ref") is False:
        bad.append("成片服装与参考图不一致")
    # problems 与剧本意图对齐：剧本明文写了的剧情元素（血迹、脏污、水渍等）不算缺陷
    script_all = ""
    for r in rows:
        sp = wpath(work, "judge", "shot%d" % int(r.get("index") or 0), "final_script.txt")
        if os.path.exists(sp):
            script_all += read_text(sp)
    INTENT_RX = ("血", "血点", "血痕", "血迹", "伤口", "污渍", "脏污", "泥", "汗", "水渍")
    # 分镜表已声明"无人物"的镜头（role=False），模型再说"主角连续性中断"属于误判
    role_by_idx = {}
    for r in rows:
        v = r.get("role")
        role_by_idx[int(r.get("index") or 0)] = (v is True or str(v).lower() in ("true", "1"))

    def _planned_no_person(p):
        hit = [int(x) for x in re.findall(r"镜\s*(\d+)", p)]
        if not hit:
            return False
        if not any(k in p for k in ("无人物", "没有人", "无主角", "空镜", "连续性中断", "中断")):
            return False
        return all(not role_by_idx.get(i, True) for i in hit)

    for p in data.get("problems", []):
        if _planned_no_person(p):
            warns.append("模型提示（分镜表已声明该镜无人物，按警告记）：%s" % p)
        elif any(k in p for k in INTENT_RX) and any(k in script_all for k in INTENT_RX):
            warns.append("模型提示（剧本已声明，按警告记）：%s" % p)
        else:
            bad.append("模型提示：%s" % p)
    print("\n验收：%s" % ("通过" if not bad else "★ 不通过 %d 条" % len(bad)))
    for b in bad:
        print("  ✗ " + b)
    for w in warns:
        print("  ! " + w)
    print("明细已写入 audit.json")
    if bad:
        sys.exit(2)
    return data


def normalize_lufs(video, out=None, target=-14.0, limit=0.70, passes=3):
    """把整片响度归一到 target LUFS（单遍增益 + 限幅，不用 loudnorm 动态模式），视频不重编码。
    限幅会把峰值压掉、连带把整体响度吃掉 1~2 dB，所以量一次改一次、最多 passes 轮，
    偏差进了 0.5 dB 就收手，避免无意义反复编码。"""
    out = out or video
    for k in range(passes):
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", out,
                            "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        m = re.findall(r"I:\s+(-?[0-9.]+) LUFS", p.stderr or "")
        peak = re.findall(r"Peak:\s+(-?[0-9.]+) dBFS", p.stderr or "")
        cur = float(m[-1]) if m else None
        if cur is None:
            print("★ 读不到响度，跳过归一")
            return out
        gain = target - cur
        if abs(gain) <= 0.5:
            print("电平 %.1f LUFS（真峰 %s），已在目标内" % (cur, peak[-1] if peak else "?"))
            return out
        print("电平 %.1f LUFS → 目标 %.1f，增益 %+.1f dB%s"
              % (cur, target, gain, "（第 %d 轮）" % (k + 1) if k else ""))
        tmp = out + ".tmp.mp4"
        sh(["ffmpeg", "-y", "-loglevel", "error", "-i", out, "-c:v", "copy",
            "-af", "volume=%.2fdB,alimiter=level=disabled:limit=%.2f:attack=3:release=80"
            % (gain, limit),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp])
        os.replace(tmp, out)
    return out


def cmd_level(work, video, out=None, target=-14.0):
    """整片电平归一到 target LUFS，限幅到 -3 dBFS 以内，视频不重编码。"""
    out = out or video
    normalize_lufs(video, out, target)
    print("电平已归一: %s" % out)


# ---------------------------------------------------------------- 成本核算（v1.4.1）

# 火山方舟视频生成模型牌价，单位 元/百万 token（官方文档 82379/1544106，2026-12 核）
# 元组 = (输入不含视频, 输入含视频)；复刻链路必带原片片段，走"含视频"档
GEN_RATES = {
    "doubao-seedance-2-0-mini":  {"720p": (23.0, 14.0)},
    "doubao-seedance-2-0-fast":  {"720p": (37.0, 22.0)},
    "doubao-seedance-2-0":       {"720p": (46.0, 28.0), "1080p": (51.0, 31.0)},
    "doubao-seedance-2-5-flash": {"720p": (46.0, 28.0)},
    "doubao-seedance-2-5":       {"720p": (70.0, 42.0), "1080p": (77.0, 46.0)},
}


def gen_tokens(in_sec, out_sec, w, h, fps):
    """官方估算式：(输入视频时长+输出视频时长) × 宽 × 高 × 帧率 ÷ 1024"""
    return (in_sec + out_sec) * w * h * fps / 1024.0


def shot_cost(model, in_sec, out_sec, w, h, fps, res="720p"):
    rates = GEN_RATES.get(model, {}).get(res)
    if not rates:
        return None
    rate = rates[1] if in_sec > 0 else rates[0]
    return gen_tokens(in_sec, out_sec, w, h, fps) / 1e6 * rate


def cmd_cost(work, model=None, compare=None, runs=None, in_sec=None,
             width=720, height=1280, fps=24, res="720p"):
    """统一成本口径：按镜数/时长/模型折算单条花费，可与另一个模型对比差额"""
    rows = read_json(wpath(work, "shots.json"), []) or []
    if not rows:
        rows = read_json(wpath(work, "plan.json"), []) or []
    if not rows:
        print("缺少 shots.json / plan.json，无法核算")
        sys.exit(2)
    refcfg = read_json(wpath(work, "ref.json"), {}) or {}
    model = model or refcfg.get("genModel") or DEFAULT_GEN_MODEL
    compare = compare or DEFAULT_GEN_MODEL

    durs = [(int(r.get("index") or i + 1), int(r.get("dur") or 0)) for i, r in enumerate(rows)]
    out_total = sum(d for _, d in durs)
    per_shot_in = in_sec if in_sec else None

    print("计费口径（火山方舟官方折算，无平台计费接口可查，属估算）")
    print("  输出规格: %dx%d @ %dfps  共 %d 镜 / %d 秒" % (width, height, fps, len(durs), out_total))

    def total(m):
        s = 0.0
        for _, d in durs:
            cin = per_shot_in if per_shot_in is not None else d
            c = shot_cost(m, cin, d, width, height, fps, res)
            if c is None:
                return None
            s += c
        return s

    t_main, t_cmp = total(model), total(compare)
    if t_main is None:
        print("  ✗ 未收录模型 %s 的牌价，可选: %s" % (model, "、".join(sorted(GEN_RATES))))
        sys.exit(2)

    tok = gen_tokens(per_shot_in if per_shot_in is not None else durs[0][1],
                     durs[0][1], width, height, fps)
    print("  单镜 token 用量: %.0f /镜（输入 %s 秒 + 输出 %d 秒）"
          % (tok, "%.1f" % (per_shot_in if per_shot_in is not None else durs[0][1]), durs[0][1]))
    print("")
    print("  %-26s %8.2f 元/条  %6.2f 元/镜  %5.2f 元/输出秒"
          % (model, t_main, t_main / len(durs), t_main / max(out_total, 1)))
    if t_cmp is not None and compare != model:
        print("  %-26s %8.2f 元/条  %6.2f 元/镜  %5.2f 元/输出秒"
              % (compare, t_cmp, t_cmp / len(durs), t_cmp / max(out_total, 1)))
        d = t_main - t_cmp
        print("  差额: %+.2f 元/条（%+.2f 元/镜，%.2f 倍）"
              % (d, d / len(durs), (t_main / t_cmp) if t_cmp else 0))
    if runs:
        print("")
        print("  实际生成 %d 次（重试 %d 次）: %s 约 %.2f 元，%s 约 %.2f 元"
              % (runs, runs - len(durs), model, t_main * runs / len(durs),
                 compare, (t_cmp or 0) * runs / len(durs)))
        if t_cmp is not None and compare != model:
            print("  本单因换模型多花: 约 %.2f 元" % ((t_main - t_cmp) * runs / len(durs)))
    write_json(wpath(work, "cost.json"), {
        "model": model, "compare": compare, "shots": len(durs),
        "out_sec": out_total, "res": "%dx%d@%d" % (width, height, fps),
        "per_shot_yuan": round(t_main / len(durs), 3),
        "total_yuan": round(t_main, 2),
        "compare_total_yuan": round(t_cmp, 2) if t_cmp is not None else None,
        "diff_yuan": round(t_main - t_cmp, 2) if t_cmp is not None else None,
        "runs": runs, "note": "按火山方舟官方 token 牌价折算，平台实际扣费未公开"
    })
    print("")
    print("  已写入 cost.json")


def cmd_stable(work, out, target=None):
    """v1.5 稳定性闸门：提速后最容易坏的五件事，逐项硬检查，全过才算能交付。"""
    meta = read_json(wpath(work, "source_meta.json"), {}) or {}
    m = probe_media(out)
    target = float(target) if target else float(meta.get("duration") or 0)
    bad = []

    # 1 帧率必须是整数，且提速后应当 >= 24（掉帧观感的根源）
    fps = m.get("fps") or 0
    if abs(fps - round(fps)) > 0.01:
        bad.append("帧率 %.3f 非整数，丢/补帧不可控" % fps)
    print("① 帧率: %.3f fps  %s" % (fps, "OK" if abs(fps - round(fps)) <= 0.01 else "★"))

    # 2 冻帧：>=0.4 秒画面无变化
    p = sh(["ffmpeg", "-i", out, "-vf", "freezedetect=n=-55dB:d=0.4",
            "-map", "0:v", "-f", "null", "-"], check=False)
    freezes = re.findall(r"freeze_duration:\s*([0-9.]+)", p.stderr or "")
    freezes = [float(x) for x in freezes if float(x) >= 0.4]
    if freezes:
        bad.append("冻帧 %d 处（最长 %.2f 秒）" % (len(freezes), max(freezes)))
    print("② 冻帧: %s" % ("无" if not freezes else "★ %d 处 %s" % (len(freezes), freezes)))

    # 3 音画时长差 <= 1 帧
    vd = float(m["duration"])
    ad = None
    pj = sh(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", out], check=False)
    try:
        for s in json.loads(pj.stdout).get("streams", []):
            if s.get("codec_type") == "audio":
                ad = float(s.get("duration") or 0)
    except Exception:
        pass
    if ad:
        drift = abs(vd - ad)
        frame = 1.0 / max(fps, 1)
        if drift > frame + 0.002:
            bad.append("音画时长差 %.3f 秒 > 1 帧（%.3f）" % (drift, frame))
        print("③ 音画: 视频 %.3f / 音频 %.3f，差 %.3f 秒  %s"
              % (vd, ad, drift, "OK" if drift <= frame + 0.002 else "★"))
    else:
        print("③ 音画: 无音轨，跳过")

    # 4 拼接点闪帧：每段切点前后 2 帧差分突变
    segs = read_json(wpath(work, "segments.json"), []) or []
    if len(segs) >= 2:
        acc, cuts = 0.0, []
        for s in segs[:-1]:
            acc += float(s.get("duration") or 0)
            cuts.append(acc)
        speed = (sum(float(s.get("duration") or 0) for s in segs) / vd) if vd else 1.0
        hits = []
        for c in cuts:
            t = c / speed
            p = sh(["ffmpeg", "-ss", "%.3f" % max(t - 0.2, 0), "-t", "0.4", "-i", out,
                    "-vf", "select='gt(scene,0.35)',metadata=print", "-an", "-f", "null", "-"],
                   check=False)
            n = len(re.findall(r"pts_time", p.stderr or ""))
            if n > 1:      # 切点本身有 1 次突变是正常的，>1 说明切点抖动
                hits.append(round(t, 2))
        if hits:
            bad.append("切点抖动: %s" % hits)
        print("④ 切点: %d 个切点，异常 %d 处 %s" % (len(cuts), len(hits), "OK" if not hits else "★"))

    # 5 电平
    p = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", out, "-filter_complex",
            "ebur128=peak=true", "-f", "null", "-"], check=False)
    lufs_m = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", p.stderr or "")
    peak_m = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", p.stderr or "")
    lufs = lufs_m[-1] if lufs_m else None      # 末尾那行才是汇总，前面是逐帧瞬时值
    peak = peak_m[-1] if peak_m else None
    if lufs:
        lv = float(lufs)
        ok_l = -15.0 <= lv <= -13.0
        if not ok_l:
            bad.append("响度 %.1f LUFS 不在 -14±1" % lv)
        print("⑤ 电平: %s LUFS / 真峰 %s dBFS  %s"
              % (lv, peak or "?", "OK" if ok_l else "★"))
        if peak and float(peak) > -1.0:
            bad.append("真峰 %s dBFS 高于 -1.0，有削波风险" % peak)

    # 6 与源片时长
    diff = vd - target
    print("⑥ 时长: %.3f vs 目标 %.3f，差 %+.3f 秒  %s"
          % (vd, target, diff, "OK" if abs(diff) <= 0.5 else "★超出 0.5 秒"))
    if abs(diff) > 0.5:
        bad.append("时长差 %+.3f 秒" % diff)

    write_json(wpath(work, "stable.json"),
               {"video": os.path.abspath(out), "fps": fps, "duration": vd,
                "lufs": float(lufs) if lufs else None,
                "peak": float(peak) if peak else None,
                "problems": bad})
    print("\n稳定性: %s" % ("通过" if not bad else "★ 不通过 %d 条" % len(bad)))
    for b in bad:
        print("  ✗ " + b)
    if bad:
        sys.exit(2)


# ---------------------------------------------------------------- S10 英语口播 + SRT（v1.5）

# 海外线：人物口播统一英语；画面里不出现任何字幕，字幕单独出 .srt 交付
VOICES = {
    "girl": "en-US-AnaNeural",      # 小女孩
    "boy": "en-US-AnaNeural",
    "woman": "en-US-AriaNeural",    # 成年女
    "man": "en-US-GuyNeural",       # 成年男
    "narrator": "en-US-GuyNeural",
}


def _wrap_subs(text, width=42, max_lines=2):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:                      # 超两行就均分成两行，宁短不断句
        mid = len(lines) // 2
        lines = [" ".join(lines[:mid]), " ".join(lines[mid:])]
    return "\n".join(lines)


def _srt_time(sec):
    ms = int(round(float(sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def cmd_subs(work, out=None, lang=None):
    """把 dialogue.json 出成 .srt（不烧进画面）。"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    lang = lang or ref.get("lang") or LANG_DEFAULT
    dlg = read_json(wpath(work, "dialogue.json"), [])
    if not dlg:
        die("缺少 dialogue.json（[{start,end,role,text}]），先写台词稿")
    out = out or wpath(work, "subs_%s.srt" % lang)
    blocks = []
    for i, d in enumerate(dlg, 1):
        blocks.append("%d\n%s --> %s\n%s\n" % (
            i, _srt_time(d["start"]), _srt_time(d["end"]),
            _wrap_subs(d.get(lang) or d.get("text") or "")))
    write_text(out, "\n".join(blocks))
    print("字幕: %s（%d 条 / %s / 未烧进画面）" % (os.path.abspath(out), len(dlg), lang))
    return out


def _scene_cuts(video, th=0.35):
    """返回成片里的镜头切点时间（秒）。"""
    p = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
            "select='gt(scene,%.2f)',metadata=print" % th, "-an", "-f", "null", "-"],
           check=False)
    return sorted(float(x) for x in re.findall(r"pts_time:([0-9.]+)", p.stderr or ""))


def cmd_sync(work, video=None, lang=None, fix=False, allow_vo=False, model=None):
    """口型/音画对位检查（v2.1）：台词必须落在「看得见在说话」的那一镜画面里。
    做法：detect 切点 → 找出台词起点所在的画面段 → 抽 2 帧问视觉模型「有没有人在说话」
    → 台词跨切点 / 落在没人说话的画面，都判失败。--fix 把台词吸附到该段开头。"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    lang = lang or ref.get("lang") or LANG_DEFAULT
    dlg = read_json(wpath(work, "dialogue.json"), [])
    if not dlg:
        die("缺少 dialogue.json（[{start,end,role,text}]）")
    video = video or wpath(work, "dub_src.mp4")
    if not os.path.exists(video):
        die("找不到待检查的视频: %s" % video)
    dur = float(probe_media(video)["duration"])
    cuts = [c for c in _scene_cuts(video) if 0.05 < c < dur - 0.05]
    bounds = [0.0] + cuts + [dur]
    segs = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    tmpdir = wpath(work, "_diag", "sync")
    os.makedirs(tmpdir, exist_ok=True)

    bad, warns, rows = [], [], []
    for i, d in enumerate(dlg, 1):
        text = (d.get(lang) or d.get("text") or "").strip()
        if not text:
            continue
        start, end = float(d["start"]), float(d["end"])
        k = next((j for j, (a, b) in enumerate(segs) if a <= start < b), len(segs) - 1)
        a, b = segs[k]

        # v2.2：抽帧必须落在「台词窗口」内，而不是整段画面的 30%/75%。
        # 旧口径会抽到台词开口前 1 秒（嘴还闭着），把正常的原生发声误判成"没人说话"。
        frames = []
        for n, frac in enumerate((0.2, 0.5, 0.8)):
            t = max(a + 0.04, min(b - 0.04, start + (end - start) * frac))
            fp = os.path.join(tmpdir, "line%02d_%d.jpg" % (i, n))
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.3f" % t, "-i", video,
                "-frames:v", "1", "-q:v", "3", fp])
            frames.append(("%.2fs" % t, fp))
        ask = ("这三张是同一句台词播放期间的截图（时间点 %s、%s、%s），按顺序。只输出 JSON，不要解释：\n"
               '{"frames":[{"subject":"人物近景|人物中景|人物全景|无人|只有手/物",'
               '"mouth":"张开说话|微张发音|闭合|看不到嘴|没有脸","speaking":true/false}]}\n'
               "只要任意一帧里人物的嘴是张开的、或嘴唇明显在发音（含微张发音），该帧 speaking 就是 true；"
               "三帧都闭合才整体算 false。"
               % (frames[0][0], frames[1][0], frames[2][0]))
        speaking, subjects = False, []
        try:
            txt = vision_chat(work, frames, ask, model=model or "qwen4-max", max_tokens=500)
            m = re.search(r"\{[\s\S]*\}", txt)
            data = _loads_loose(m.group(0)) if m else {}
            for fr in (data.get("frames") or []):
                subjects.append(str(fr.get("subject") or ""))
                if fr.get("speaking") is True:
                    speaking = True
        except Exception as e:
            warns.append("第%d条 视觉判定失败（%r），跳过说话检测" % (i, e))

        # 台词右端越过切点：声音会延续到下一镜，嘴和声音必然错位
        cross = max(0.0, end - (b - 0.05))
        rows.append({"index": i, "start": start, "end": end,
                     "segment": [round(a, 3), round(b, 3)], "speaking": speaking,
                     "subjects": subjects, "cross_cut": round(cross, 3)})
        if cross > 0.02:
            bad.append("第%d条 台词跨切点 %.2f 秒（%.2f 秒画面已切走，声音还在说）"
                       % (i, cross, b))
        if not speaking and subjects:
            bad.append("第%d条 台词期间画面没人说话（%s）——口型对不上，听感就是音画不同步"
                       % (i, " / ".join(s for s in subjects if s) or "未识别"))
        if start < a - 0.02:
            warns.append("第%d条 台词比该镜画面早 %.2f 秒开口" % (i, a - start))
        if fix and (cross > 0.02 or not speaking):
            d["start"] = round(a + 0.12, 3)
            d["end"] = round(min(end, b - 0.08), 3)
            print("  · 第%d条 → 吸附到 %.2f–%.2f（该镜 %0.2f–%.2f）"
                  % (i, d["start"], d["end"], a, b))

    if fix:
        write_json(wpath(work, "dialogue.json"), dlg)
    write_json(wpath(work, "sync.json"), {"video": os.path.abspath(video),
                                          "cuts": [round(c, 3) for c in cuts], "lines": rows})
    print("对位检查：%d 句 / %d 个画面段" % (len(rows), len(segs)))
    for r in rows:
        print("  第%d条 %.2f–%.2f 落在段 %.2f–%.2f  说话=%s  %s"
              % (r["index"], r["start"], r["end"], r["segment"][0], r["segment"][1],
                 "是" if r["speaking"] else "否", " | ".join(r["subjects"])))
    if warns:
        for w in warns:
            print("  ! " + w)
    if bad and not allow_vo:
        print("\n★ 对位不通过 %d 条：" % len(bad))
        for b in bad:
            print("  ✗ " + b)
        print("  处理：要么把台词挪进「有人说话」的那一镜（--fix），要么改剧本让说话镜单镜连续；"
              "整条确实要配旁白时加 --allow-vo")
        sys.exit(2)
    print("\n对位：%s" % ("通过" if not bad else "旁白放行（%d 条不在说话画面）" % len(bad)))
    return rows


# ---------------------------------------------------------------- S10 原生台词抽检（v2.2）

def _norm_words(s):
    s = (s or "").lower().replace("’", "'").replace("‘", "'")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return [w for w in s.split() if w]


_ASR_PY = r'''
import sys, json
from faster_whisper import WhisperModel
video, lang, size = sys.argv[1], (sys.argv[2] or None), sys.argv[3]
m = WhisperModel(size, device="cpu", compute_type="int8", local_files_only=True)
segs, info = m.transcribe(video, language=lang, vad_filter=True, beam_size=5,
                          condition_on_previous_text=False)
out = [{"start": round(float(s.start), 3), "end": round(float(s.end), 3),
        "text": (s.text or "").strip()} for s in segs if (s.text or "").strip()]
print("@@JSON@@" + json.dumps({"segments": out,
      "language": getattr(info, "language", None),
      "probability": float(getattr(info, "language_probability", 0) or 0)}, ensure_ascii=False))
'''


def _asr_segments(video, lang=None, size=None):
    """语音转写（可选闸门）。返回 (segments, info)；没有可用后端时返回 (None, {"error": ...})。
    lang=None 让它自动判定语言，用来抓「模型说了中文」。
    本机实测：faster-whisper 在 Python 3.13 下加载模型会段错误、torch 缺 DLL，
    所以这里不 die——ASR 不可用只跳过抽检，`dub` 仍默认保留原生音轨。"""
    size = size or os.environ.get("RC_ASR_MODEL") or "base"
    try:
        from faster_whisper import WhisperModel
    except Exception as e:
        return None, {"error": "没有 faster-whisper 模块（%s）" % str(e)[:120]}
    try:
        m = WhisperModel(size, device="cpu", compute_type="int8", local_files_only=True)
        segs, info = m.transcribe(video, language=lang, vad_filter=True,
                                  beam_size=5, condition_on_previous_text=False)
        out = [{"start": round(float(s.start), 3), "end": round(float(s.end), 3),
                "text": (s.text or "").strip()}
               for s in segs if (s.text or "").strip()]
        return out, {"language": getattr(info, "language", None),
                     "probability": round(float(getattr(info, "language_probability", 0) or 0), 3)}
    except Exception as e:
        return None, {"error": "%s: %s" % (type(e).__name__, str(e)[:180])}


def _match_line(target, segs):
    """在整片 ASR 段里滑窗找最像这句台词的一段（1-3 段合并）。
    用 ratio 与词覆盖率取高者：模型念得含糊时 ratio 低，但关键词覆盖仍在。"""
    tw = _norm_words(target)
    if not tw or not segs:
        return None
    tgt = " ".join(tw)
    best = None
    for i in range(len(segs)):
        for span in (1, 2, 3):
            if i + span > len(segs):
                break
            win = segs[i:i + span]
            heard = " ".join(s["text"] for s in win)
            hw = _norm_words(heard)
            if not hw:
                continue
            ratio = difflib.SequenceMatcher(None, tgt, " ".join(hw)).ratio()
            cover = len(set(tw) & set(hw)) / float(len(set(tw)))
            score = max(ratio, cover)
            if best is None or score > best["score"]:
                best = {"start": win[0]["start"], "end": win[-1]["end"],
                        "heard": heard, "score": round(score, 3),
                        "ratio": round(ratio, 3), "cover": round(cover, 3)}
    return best


def cmd_voice(work, video=None, lang=None, min_score=0.55, write=False, model=None):
    """原生台词抽检（v2.2）：确认生成时模型真的按台词发声、说的是目标语言。
    通过 → 原生音轨直通（口型与语音同源）；不通过 → 才回落到 TTS 配音。"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    lang = lang or ref.get("lang") or LANG_DEFAULT
    dlg = read_json(wpath(work, "dialogue.json"), [])
    if not dlg:
        die("缺少 dialogue.json")
    video = video or wpath(work, "raw_concat.mp4")
    if not os.path.exists(video):
        die("找不到待检视频: %s" % video)

    segs, info = _asr_segments(video, None, model)
    if segs is None:
        report = {"video": os.path.abspath(video), "mtime": os.path.getmtime(video),
                  "lang": lang, "ok": None, "skipped": True,
                  "reason": "本机没有可用 ASR：%s" % info.get("error")}
        write_json(wpath(work, "voice.json"), report)
        print("原生语音抽检跳过：本机没有可用 ASR 后端")
        print("  原因：%s" % info.get("error"))
        print("  处理：人工听一遍该镜音轨；`dub` 默认仍保留原生音轨，不会退回 TTS。")
        return report
    heard_lang = info.get("language")
    joined = " ".join(s["text"] for s in segs)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", joined))
    latin = len(re.findall(r"[A-Za-z]", joined))

    lines, bad, warns = [], [], []
    for i, d in enumerate(dlg, 1):
        target = (d.get(lang) or d.get("text") or "").strip()
        if not target:
            continue
        hit = _match_line(target, segs)
        row = {"index": i, "shot": d.get("shot"), "target": target,
               "start": None, "end": None, "heard": "", "score": 0.0, "ok": False}
        if hit:
            row.update(hit)
            row["ok"] = hit["score"] >= min_score
        lines.append(row)
        if not row["ok"]:
            bad.append("第%d条「%s」——识别到「%s」（相似度 %.2f）"
                       % (i, target[:44], (row.get("heard") or "无")[:44], row["score"]))

    reason = None
    if not segs:
        reason = "音轨里没有识别到人声：模型没说话（台词没写进分镜，或该镜没让角色开口）"
    elif lang == "en" and (heard_lang not in (None, "en") or cjk > latin * 0.2):
        reason = "音轨语言不是英语（ASR 判定 %s；中文 %d 字 / 英文 %d 字母）" % (heard_lang, cjk, latin)
    elif bad:
        reason = "%d 条台词没说对" % len(bad)

    ok = reason is None
    report = {"video": os.path.abspath(video), "mtime": os.path.getmtime(video),
              "lang": lang, "asr_lang": heard_lang, "asr_prob": info.get("probability"),
              "model": model or os.environ.get("RC_ASR_MODEL") or "base",
              "segments": segs, "lines": lines, "ok": ok, "reason": reason,
              "min_score": min_score}
    write_json(wpath(work, "voice.json"), report)

    print("原生语音抽检：%s" % ("通过" if ok else "不通过"))
    print("  ASR 语言=%s(%.2f) / 识别 %d 段 / 中文 %d 字、英文 %d 字母"
          % (heard_lang, info.get("probability") or 0, len(segs), cjk, latin))
    for r in lines:
        print("  %s 第%d条 score=%.2f  %s  %s"
              % ("✓" if r["ok"] else "✗", r["index"], r["score"],
                 "%.2f-%.2f" % (r["start"], r["end"]) if r["start"] is not None else "--",
                 (r["heard"] or "（无）")[:60]))
    if not ok:
        print("  原因：%s" % reason)
        print("  处理：把台词原文写进该镜脚本（dialogue.json 补 shot 字段）重出该镜；"
              "实在不行才用 `dub --mode tts` 后期配音，但口型对不上要接受。")

    if write and ok:
        for r in lines:
            d = dlg[r["index"] - 1]
            d["start"], d["end"] = r["start"], r["end"]
            d["heard"] = r["heard"]
        write_json(wpath(work, "dialogue.json"), dlg)
        print("  已把实测发声时间写回 dialogue.json（字幕/对位按真实语音走）")
    return report


def cmd_dub(work, video=None, out=None, lang=None, ambient_db=-11.0, max_atempo=1.35,
            voice=None, bed="duck", mode="native"):
    """英语口播。mode=native（默认）：直接用模型原生音轨——生成时已按台词发声，口型与语音同源；
    mode=auto：voice 抽检判定没说对才回落 TTS；mode=tts：强制重配（口型会对不上，仅兜底）。
    音画基线不变（-c:v copy），只重做音轨。"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    lang = lang or ref.get("lang") or LANG_DEFAULT
    dlg = read_json(wpath(work, "dialogue.json"), [])
    if not dlg:
        die("缺少 dialogue.json（[{start,end,role,text}]）")
    video = video or wpath(work, "dub_src.mp4")
    if not os.path.exists(video):
        die("找不到待配音的视频: %s" % video)
    out = out or wpath(work, "dub_%s.mp4" % lang)

    # v2.2：原生音画同出优先。模型生成时已按台词发声，后期再 TTS 只会错位。
    if mode in ("auto", "native"):
        v = read_json(wpath(work, "voice.json"), {}) or {}
        same = (v.get("video")
                and os.path.abspath(v["video"]) == os.path.abspath(video)
                and abs(float(v.get("mtime") or 0) - os.path.getmtime(video)) < 1.0)
        failed = bool(same and v.get("ok") is False)
        if mode == "auto" and failed:
            print("voice 判定台词没说对，回落 TTS：%s" % (v.get("reason") or "未通过"))
        else:
            if failed:
                print("注意：voice 判定未通过（%s），按 --mode native 仍保留原生音轨"
                      % (v.get("reason") or "未通过"))
            elif not same:
                print("没有这条视频的 voice 结论，按原生音轨直通（口型与语音同源）")
            tmp = out + ".tmp.mp4"
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp])
            os.replace(tmp, out)
            print("原生音轨直通：%s" % os.path.abspath(out))
            normalize_lufs(out, target=-14.0)
            return out

    import asyncio
    try:
        import edge_tts
    except Exception:
        die("未安装 edge-tts（pip install edge-tts）")
    segs = read_json(wpath(work, "segments.json"), []) or []
    tmp = wpath(work, "_diag", "tts")
    os.makedirs(tmp, exist_ok=True)

    parts, filters, labels = [], [], []
    for i, d in enumerate(dlg, 1):
        text = d.get(lang) or d.get("text") or ""
        if not text.strip():
            continue
        v = voice or VOICES.get(str(d.get("role") or "woman"), VOICES["woman"])
        fp = os.path.join(tmp, "line%02d.mp3" % i)
        speed = float(d.get("rate") or 0)

        async def _say(t=text, vv=v, path=fp, rt=speed):
            await edge_tts.Communicate(t, vv, rate="%+d%%" % int(rt)).save(path)
        for attempt in range(3):
            try:
                asyncio.run(_say())
                break
            except Exception as e:
                if attempt == 2:
                    die("TTS 失败（第 %d 条）：%s" % (i, e))
                time.sleep(1.5)
        m = probe_media(fp)
        slot = float(d["end"]) - float(d["start"])
        tempo = 1.0
        if m["duration"] > slot > 0:
            tempo = min(m["duration"] / slot, max_atempo)
            print("  第%d条 %.2f 秒 > 槽位 %.2f 秒 → 加速 %.2fx" % (i, m["duration"], slot, tempo))
        chain = "atempo=%.4f," % tempo if tempo > 1.001 else ""
        # 单条语音先归一到 -14 LUFS：单条全是人声，测量准；贴回时间轴后不再整体提增益
        # （整条含长静音时 loudnorm 会为了凑 -14 把人声推到削波）
        filters.append("[%d:a]%sloudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
                       "adelay=%d|%d[l%d]"
                       % (len(parts) + 1, chain, int(float(d["start"]) * 1000),
                          int(float(d["start"]) * 1000), i))
        parts.append(fp)
        labels.append("[l%d]" % i)

    if not parts:
        die("dialogue.json 里没有可配音的台词")
    # 输入 0 是成片，1..n 是各条配音
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", video]
    for p in parts:
        cmd += ["-i", p]
    # 底噪来源（v2.0.2）——模型生成的分镜会自带源语（中文）对白，直接压低混进来会和英语口播叠音：
    #   duck（默认）= 保留原环境声，但在每句口播窗口内把原声硬静音（窗口 = start-0.35 ~ end+0.15）
    #   none        = 原声整轨丢弃，只留英语口播（原声里人声太多时用这个）
    #   ambient     = 原样压低混入（旧行为，仅在确认原声零人声时用）
    if bed == "none":
        amb = ("anullsrc=r=48000:cl=stereo,atrim=0:%.3f[amb]"
               % (float(probe_media(video)["duration"]) + 0.5))
    else:
        amb = "[0:a]volume=%.1fdB" % ambient_db
        if bed == "duck":
            wins = ["between(t,%.3f,%.3f)" % (max(0.0, float(d["start"]) - 0.35),
                                              float(d["end"]) + 0.15) for d in dlg]
            if wins:
                amb += ",volume=0:enable='%s'" % "+".join(wins)
        amb += ",aresample=48000[amb]"
    mix = amb + ";" + ";".join(filters)
    mix += ";%s[amb]amix=inputs=%d:duration=first:dropout_transition=0:normalize=0[mix0]"
    mix = mix % ("".join(labels), len(labels) + 1)
    # 压混后再统一提电平到 -14 LUFS 量级（与 S9 同一套参数，避免两条链路响度不一致）
    # apad + -shortest：混音链会比视频短几十毫秒，用静音补齐尾部，保证音画同长
    mix += (";[mix0]volume=16dB,alimiter=level=disabled:limit=0.7:attack=3:release=80,"
            "apad[mix]")
    cmd += ["-filter_complex", mix, "-map", "0:v", "-map", "[mix]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", "-shortest", out]
    sh(cmd)
    m = probe_media(out)
    print("配音成片: %s（%.3f 秒 / %d 条%s口播）"
          % (os.path.abspath(out), m["duration"], len(parts), lang))
    # 底噪一改（duck/none），混音后的整片响度就跟固定 +16dB 对不上了；
    # 这里按实测值补一次归一，保证 -14 LUFS±1 这条闸门不看运气
    normalize_lufs(out, out, -14.0)
    return out


def cmd_verify(work, out, speed=1.0):
    meta = read_json(wpath(work, "source_meta.json"), {})
    m = probe_media(out)
    src = float(meta.get("duration") or 0)
    print("源片: %.3f 秒 %sx%s %s" % (src, meta.get("width"), meta.get("height"),
                                     meta.get("acodec") or "无音轨"))
    print("成片: %.3f 秒 %sx%s %s" % (m["duration"], m["width"], m["height"],
                                     m["acodec"] or "无音轨"))
    # 提速版要折算回原速再比，否则必然差出一大截（v1.4.1）
    if speed and abs(speed - 1.0) > 1e-6:
        parsed = m["duration"] * speed
        print("提速 %.2fx：折算回原速 %.3f 秒" % (speed, parsed))
        diff = parsed - src
    else:
        diff = m["duration"] - src
    print("时长差: %+.3f 秒  %s" % (diff, "OK" if abs(diff) <= 0.5 else "★超出 0.5 秒"))
    if meta.get("height") and m["height"] and meta["height"] != m["height"]:
        print("分辨率: 源片 %sP → 成片 %sP（复刻按平台最高 720P 出片，属预期）"
              % (meta["height"], m["height"]))
    if meta.get("has_audio") and not m["has_audio"]:
        print("★ 成片丢音轨")
    return abs(diff) <= 0.5


def cmd_status(work):
    meta = read_json(wpath(work, "source_meta.json"), {})
    shots = read_json(wpath(work, "shots.json"), []) or []
    task = read_json(wpath(work, "task.json"), {}) or {}
    segs = read_json(wpath(work, "segments.json"), []) or []
    print("work: %s" % os.path.abspath(work))
    print("源片: %.3f 秒 %sx%s" % (float(meta.get("duration") or 0),
                                   meta.get("width"), meta.get("height")))
    print("分镜: %d 镜 / 目标 %s 秒" % (len(shots), sum(int(r["dur"]) for r in shots) if shots else 0))
    print("任务: %s (%s)" % (task.get("taskId") or task.get("id") or "未创建",
                             task.get("status") or "-"))
    print("分段: %d 段 / %.3f 秒" % (len(segs), sum(float(s.get("duration") or 0) for s in segs)))
    rep = read_json(wpath(work, "judge", "deai_report.json"), {}) or {}
    total = rep.get("total")
    deai_ok = isinstance(total, (int, float)) and float(total) >= 80
    rewritten = 0
    jd = wpath(work, "judge")
    if os.path.isdir(jd):
        for d in os.listdir(jd):
            if d.startswith("shot") and os.path.exists(os.path.join(jd, d, "final_script.pre-deai.txt")):
                rewritten += 1
    finals = []
    if os.path.isdir(work):
        finals = [f for f in os.listdir(work) if f.lower().endswith(".mp4")]
        finals.sort(key=lambda f: os.path.getmtime(os.path.join(work, f)), reverse=True)
    refcfg = read_json(wpath(work, "ref.json"), {}) or {}
    steps = [
        ("S0 人物替换", True if refcfg.get("referenceImageId") else True,
         ("%s → @图片1（参考图 %s）" % ("、".join(refcfg.get("replace") or []) or "未指定角色",
                                     refcfg.get("refName") or refcfg.get("referenceImageId")))
         if refcfg.get("referenceImageId") else "未启用（沿用原片人物）"),
        ("S1 抽帧", os.path.isdir(wpath(work, "frames", "small")) and
         len(os.listdir(wpath(work, "frames", "small"))) > 0, ""),
        ("S2 逐帧分析", os.path.exists(wpath(work, "frame_descriptions.json")), ""),
        ("S2 整体叙述", os.path.exists(wpath(work, "synthesis.md")), ""),
        ("S3 切镜", bool(shots), "%d 镜 / %d 秒" % (len(shots), sum(int(r["dur"]) for r in shots)) if shots else ""),
        ("S4 导演裁决", os.path.exists(wpath(work, "judge", "summary.json")), ""),
        ("S5 去AI味扫描", bool(rep),
         ("%s 分%s" % (total, "" if deai_ok else " ★未过线")) if total is not None else ""),
        ("S6 去AI味改写", True if (deai_ok or rewritten) else False,
         ("已改写 %d 镜" % rewritten) if rewritten else ("无需改写" if deai_ok else "待改写")),
        ("S7 汇总剧本", os.path.exists(wpath(work, "storyboard_final.txt")), ""),
        ("S8 提交生成", bool(segs), ""),
        ("S9 拼接成片", bool(finals), finals[0] if finals else ""),
    ]
    print("\n进度:")
    for name, ok, note in steps:
        print("  [%s] %s%s" % ("✓" if ok else " ", name, ("  " + note) if note else ""))


def cmd_check(work):
    """生成前自检：分镜时长、剧本完整性、任务参数"""
    problems = []
    rows = read_json(wpath(work, "shots.json"), []) or []
    meta = read_json(wpath(work, "source_meta.json"), {}) or {}
    if not rows:
        problems.append("缺少 shots.json")
    for r in rows:
        d = int(r.get("dur") or 0)
        if not (MIN_SHOT_DUR <= d <= MAX_SHOT_DUR):
            problems.append("镜%d 时长 %ds 超出 %d-%ds" % (r["index"], d, MIN_SHOT_DUR, MAX_SHOT_DUR))
        if not os.path.exists(wpath(work, "judge", "shot%d" % r["index"], "final_script.txt")):
            problems.append("镜%d 缺少定稿脚本" % r["index"])
    total = sum(int(r.get("dur") or 0) for r in rows)
    src = float(meta.get("duration") or 0)
    # 平台单镜下限 4 秒：源片短于 4×镜数时，总时长必然大于源片，这不算错
    floor = MIN_SHOT_DUR * len(rows) if rows else 0
    if rows and src and abs(total - src) > 0.5 and total < floor - 0.5:
        problems.append("总时长 %d 与源片 %.3f 不一致（低于 %d 镜 × %d 秒的下限）"
                        % (total, src, len(rows), MIN_SHOT_DUR))
    if not os.path.exists(wpath(work, "storyboard_final.txt")):
        problems.append("缺少 storyboard_final.txt（未跑 build）")
    dr = read_json(wpath(work, "judge", "deai_report.json"), None)
    if dr is None:
        problems.append("未跑 deai（S5 去 AI 味扫描），成片必带 AI 味")
    else:
        bad = [s for s in dr.get("shots", []) if s.get("score", 100) < 80]
        if bad:
            problems.append("去 AI 味未达标镜头: %s（跑 `deai --force` 改写）"
                            % ",".join("镜%d(%d分)" % (s["index"], s["score"]) for s in bad))
        hard = [s for s in dr.get("shots", [])
                if any(h.get("code") in ("S1", "P2")
                       for h in (s.get("hits") or []) + (s.get("structure") or []))]
        if hard:
            problems.append("命中硬规则 S1(台词镜拆镜)/P2(慢动作): %s（跑 `deai --force` 必须改）"
                            % ",".join("镜%d" % s["index"] for s in hard))
    sy = read_json(wpath(work, "sync.json"), None)
    if sy:
        badl = [l for l in (sy.get("lines") or [])
                if (not l.get("speaking")) or float(l.get("cross_cut") or 0) > 0.02]
        if badl:
            problems.append("音画对位未过（sync）: %s — 台词要挪进有人说话的画面"
                            % ",".join("第%d条" % l["index"] for l in badl))
    # v2.2：台词必须落在具体镜头的定稿脚本里，模型才会原生按台词发声
    dlg = read_json(wpath(work, "dialogue.json"), []) or []
    shotmap = {int(r["index"]): r for r in rows}
    for i, d in enumerate(dlg, 1):
        line = (d.get("text") or "").strip()
        if not line:
            continue
        si = d.get("shot")
        if not si:
            problems.append("第%d条台词没有 shot 字段（不知道写进哪一镜，模型会自己编对白）" % i)
            continue
        try:
            si = int(si)
        except Exception:
            problems.append("第%d条台词 shot=%r 不是数字" % (i, d.get("shot")))
            continue
        if si not in shotmap:
            problems.append("第%d条台词 shot=%d 不存在" % (i, si))
            continue
        body = read_text(wpath(work, "judge", "shot%d" % si, "final_script.txt"))
        if line not in body:
            problems.append("镜%d 定稿脚本里没有第%d条台词原文「%s」——模型会自造对白（实测出过中文）"
                            % (si, i, line[:40]))
        words = len(re.findall(r"[A-Za-z']+", line))
        dur = int(shotmap[si].get("dur") or 4)
        if words > dur * 2.8:
            problems.append("镜%d 台词 %d 词，超过 %d 秒可容纳量" % (si, words, dur))
    refcfg = read_json(wpath(work, "ref.json"), {}) or {}
    if refcfg.get("referenceImageId"):
        sb = read_text(wpath(work, "storyboard_final.txt"))
        if "@图片1" not in sb:
            problems.append("已登记参考图，但剧本里没有 @图片1（人物不会被替换；查 ref.json 的 replace 名单是否匹配原片角色名）")
        if not refcfg.get("characterRefMapping"):
            problems.append("参考图缺 characterRefMapping（平台不知道该替换谁）")
    elif refcfg.get("replace"):
        problems.append("登记了替换角色 %s 但没有参考图 id（跑 `ref --image <图>` 上传）"
                        % "、".join(refcfg["replace"]))
    if problems:
        print("自检未通过:")
        for p in problems:
            print("  ✗ " + p)
        sys.exit(2)
    print("自检通过: %d 镜 / 合计 %d 秒 / 源片 %.3f 秒" % (len(rows), total, src))
    print("★ 仍需确认：用户是否已明确同意生成？未同意不得 create/generate。")


# ---------------------------------------------------------------- 入口

def main():
    ap = argparse.ArgumentParser(prog="rc.py", description="小剧场复刻 v2.2 流水线（S0-S10：原生音画同出 + sync 对位闸门）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        p = sub.add_parser(name)
        p.add_argument("work")
        return p, fn

    p = sub.add_parser("init"); p.add_argument("work")
    p = sub.add_parser("upload"); p.add_argument("work"); p.add_argument("file")
    p.add_argument("--kind", default="video", help="video=源片（写进 source_meta.json）/ ref=参考图（写进 ref.json）")
    p.add_argument("--name")
    p = sub.add_parser("ref"); p.add_argument("work")
    p.add_argument("--image", help="参考图本地路径；给了就顺带上传")
    p.add_argument("--replace", help='要替换的原片角色名，多个用逗号：--replace "粉色衣服的女孩"')
    p.add_argument("--role-name", default=None)
    p.add_argument("--look", choices=["ref", "src"], default=None,
                   help="造型口径：ref=全取参考图（默认），src=只换脸、服装沿用原片")
    p = sub.add_parser("probe"); p.add_argument("work"); p.add_argument("video")
    p.add_argument("--fps", type=float, default=5)
    p = sub.add_parser("frames"); p.add_argument("work"); p.add_argument("video")
    p.add_argument("--fps", type=float, default=5); p.add_argument("--width", type=int, default=360)
    p = sub.add_parser("analyze"); p.add_argument("work")
    p.add_argument("--full", action="store_true"); p.add_argument("--synth", action="store_true")
    p.add_argument("--batch", type=int, default=15); p.add_argument("--fps", type=float, default=5)
    p = sub.add_parser("split"); p.add_argument("work")
    p.add_argument("--total", type=float); p.add_argument("--shots", type=int)
    p.add_argument("--plan"); p.add_argument("--fps", type=float, default=5)
    p = sub.add_parser("playbook"); p.add_argument("work")
    p.add_argument("--ref-image"); p.add_argument("--desc", default=""); p.add_argument("--fps", type=float)
    p = sub.add_parser("playbook-run"); p.add_argument("work")
    p.add_argument("--models"); p.add_argument("--only")
    p = sub.add_parser("deai"); p.add_argument("work")
    p.add_argument("--only"); p.add_argument("--force", action="store_true")
    p.add_argument("--model"); p.add_argument("--max-rounds", type=int, default=2)
    p.add_argument("--below", type=float, default=80, help="改写阈值，默认 80；配合 --force 可打磨 80-95 分的镜头")
    p = sub.add_parser("norm"); p.add_argument("work")
    p.add_argument("--only"); p.add_argument("--dry", action="store_true")
    p.add_argument("--look", choices=["ref", "src"], default=None)
    p = sub.add_parser("build"); p.add_argument("work")
    p.add_argument("--role-name", default="围裙女子"); p.add_argument("--ref", default="摩西1")
    p.add_argument("--out-name", default="storyboard_final.txt")
    p = sub.add_parser("create"); p.add_argument("work")
    p.add_argument("--video"); p.add_argument("--ref-image"); p.add_argument("--name", default="小剧场复刻")
    p.add_argument("--model", help="生成模型；不传则沿用 ref.json 的 genModel，再回落 %s" % DEFAULT_GEN_MODEL); p.add_argument("--ratio", default="720x1280")
    p = sub.add_parser("poll"); p.add_argument("work")
    p.add_argument("--targets"); p.add_argument("--interval", type=int, default=10)
    p.add_argument("--timeout", type=int, default=1800)
    p = sub.add_parser("storyboard"); p.add_argument("work")
    p.add_argument("--role-name", default="围裙女子"); p.add_argument("--model")
    p = sub.add_parser("submit"); p.add_argument("work"); p.add_argument("--role-name", default="围裙女子")
    p = sub.add_parser("force"); p.add_argument("work"); p.add_argument("--role-name", default="围裙女子")
    p = sub.add_parser("generate"); p.add_argument("work")
    p.add_argument("--indexes"); p.add_argument("--model")
    p = sub.add_parser("retry"); p.add_argument("work"); p.add_argument("index"); p.add_argument("--model")
    p = sub.add_parser("adopt"); p.add_argument("work"); p.add_argument("--indexes")
    p = sub.add_parser("save"); p.add_argument("work")
    p.add_argument("--prefix", default="小剧场复刻"); p.add_argument("--indexes")
    p = sub.add_parser("material"); p.add_argument("work"); p.add_argument("--out-dir", default="segments")
    p = sub.add_parser("concat"); p.add_argument("work"); p.add_argument("--out", required=True)
    p.add_argument("--segments")
    p.add_argument("--speed", type=float, default=1.0, help="提速倍率，自动吸附到 1.00/1.05/1.10/1.15/1.20")
    p.add_argument("--target", type=float, help="目标时长（源片秒数）；给了就按总时长反算倍率，忽略 --speed")
    p.add_argument("--fps-out", type=int, default=None, help="输出帧率，提速默认 30")
    p.add_argument("--max-trim", type=float, default=0.40, help="每段首尾最多削多少秒静止帧")
    p.add_argument("--no-trim", action="store_true", help="不削每段首尾静止帧")
    p = sub.add_parser("stable"); p.add_argument("work"); p.add_argument("--out", required=True)
    p.add_argument("--target", type=float, help="目标时长，默认取 source_meta 的源片时长")
    p = sub.add_parser("subs"); p.add_argument("work")
    p.add_argument("--out"); p.add_argument("--lang", default=None)
    p = sub.add_parser("sync"); p.add_argument("work")
    p.add_argument("--video", help="成片或待配音视频，默认 <work>/dub_src.mp4")
    p.add_argument("--lang", default=None)
    p.add_argument("--fix", action="store_true", help="把台词吸附到所在画面段开头")
    p.add_argument("--allow-vo", action="store_true", help="允许纯旁白（台词不在说话画面）")
    p.add_argument("--model", help="视觉判定模型，默认 qwen4-max")
    p = sub.add_parser("dub"); p.add_argument("work")
    p.add_argument("--video", help="待配音的成片，默认 <work>/dub_src.mp4")
    p.add_argument("--out"); p.add_argument("--lang", default=None)
    p.add_argument("--voice", help="强制指定 edge-tts 声线，覆盖 role 默认")
    p.add_argument("--ambient-db", type=float, default=-11.0, help="原环境声压低多少 dB")
    p.add_argument("--bed", default="duck", choices=["duck", "none", "ambient"],
                   help="原声处理：duck=口播窗口内静音原声（默认）；none=丢弃原声；ambient=原样压低")
    p.add_argument("--mode", default="native", choices=["native", "auto", "tts"],
                   help="native=原生音轨直通（默认，口型同步）；auto=voice 判定失败才 TTS；tts=强制重配")
    p = sub.add_parser("voice"); p.add_argument("work")
    p.add_argument("--video", help="待检视频，默认 <work>/raw_concat.mp4")
    p.add_argument("--lang", default=None, help="目标语言，默认取 ref.json.lang（en）")
    p.add_argument("--min", type=float, default=0.55, dest="min_score",
                   help="台词相似度阈值，默认 0.55")
    p.add_argument("--write", action="store_true", help="把实测发声时间写回 dialogue.json")
    p.add_argument("--model", help="faster-whisper 模型，默认 base（可用 RC_ASR_MODEL 覆盖）")
    p = sub.add_parser("level"); p.add_argument("work"); p.add_argument("--video", required=True)
    p.add_argument("--out", help="默认原地覆盖")
    p.add_argument("--target", type=float, default=-14.0, help="目标整片响度 LUFS，默认 -14")
    p = sub.add_parser("audit"); p.add_argument("work"); p.add_argument("--video")
    p.add_argument("--ref-image"); p.add_argument("--model")
    p = sub.add_parser("cost"); p.add_argument("work")
    p.add_argument("--model", help="本次用的生成模型，默认取 ref.json 的 genModel")
    p.add_argument("--compare", help="对比基准模型，默认 doubao-seedance-2-0-mini")
    p.add_argument("--runs", type=int, help="实际生成次数（含重试），给了就按真实次数算总账")
    p.add_argument("--in-sec", type=float, help="单镜输入视频时长，默认等于该镜输出时长")
    p.add_argument("--width", type=int, default=720); p.add_argument("--height", type=int, default=1280)
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--res", default="720p", choices=["720p", "1080p"])
    p = sub.add_parser("verify"); p.add_argument("work"); p.add_argument("--out", required=True)
    p.add_argument("--speed", type=float, default=1.0, help="成片的提速倍率；给了就折算回原速再比时长")
    p = sub.add_parser("status"); p.add_argument("work")
    p = sub.add_parser("check"); p.add_argument("work")

    a = ap.parse_args()
    c = a.cmd
    if c == "init": cmd_init(a.work)
    elif c == "upload": cmd_upload(a.work, a.file, a.kind, a.name)
    elif c == "ref": cmd_ref(a.work, a.image, a.replace, a.role_name, a.look)
    elif c == "probe": cmd_probe(a.work, a.video, a.fps)
    elif c == "frames": cmd_frames(a.work, a.video, a.fps, a.width)
    elif c == "analyze": cmd_analyze(a.work, a.full, a.synth, a.batch, a.fps)
    elif c == "split": cmd_split(a.work, a.total, a.shots, a.plan, a.fps)
    elif c == "playbook": cmd_playbook(a.work, a.ref_image, a.desc, a.fps)
    elif c == "playbook-run": cmd_playbook_run(a.work, a.models, a.only)
    elif c == "deai": cmd_deai(a.work, a.only, a.force, a.model, a.max_rounds, a.below)
    elif c == "norm": cmd_norm(a.work, a.only, a.dry, a.look)
    elif c == "build": cmd_build(a.work, a.role_name, a.ref, a.out_name)
    elif c == "create": cmd_create(a.work, a.video, a.ref_image, a.name, a.model, a.ratio)
    elif c == "poll": cmd_poll(a.work, a.targets, a.interval, a.timeout)
    elif c == "storyboard": cmd_storyboard(a.work, a.role_name, a.model)
    elif c == "submit": cmd_submit(a.work, a.role_name)
    elif c == "force": cmd_force(a.work, a.role_name)
    elif c == "generate": cmd_generate(a.work, a.indexes, a.model)
    elif c == "retry": cmd_retry(a.work, a.index, a.model)
    elif c == "adopt": cmd_adopt(a.work, a.indexes)
    elif c == "save": cmd_save(a.work, a.prefix, a.indexes)
    elif c == "material": cmd_material(a.work, a.out_dir)
    elif c == "concat": cmd_concat(a.work, a.out, a.segments, a.speed, not a.no_trim,
                                   a.target, a.fps_out, a.max_trim)
    elif c == "stable": cmd_stable(a.work, a.out, a.target)
    elif c == "subs": cmd_subs(a.work, a.out, a.lang)
    elif c == "sync": cmd_sync(a.work, a.video, a.lang, a.fix, a.allow_vo, a.model)
    elif c == "dub": cmd_dub(a.work, a.video, a.out, a.lang, a.ambient_db, voice=a.voice,
                             bed=a.bed, mode=a.mode)
    elif c == "voice": cmd_voice(a.work, a.video, a.lang, a.min_score, a.write, a.model)
    elif c == "level": cmd_level(a.work, a.video, a.out, a.target)
    elif c == "audit": cmd_audit(a.work, a.video, a.ref_image, a.model)
    elif c == "cost": cmd_cost(a.work, a.model, a.compare, a.runs, a.in_sec,
                               a.width, a.height, a.fps, a.res)
    elif c == "verify": cmd_verify(a.work, a.out, a.speed)
    elif c == "status": cmd_status(a.work)
    elif c == "check": cmd_check(a.work)


if __name__ == "__main__":
    main()
