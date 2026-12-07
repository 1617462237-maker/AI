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
    print("\n总时长校验: %d 秒  vs 源片 %.3f 秒  %s"
          % (s, src_dur, "OK" if abs(s - src_dur) <= 0.5 else "★不一致，必须调整"))
    bad = [r["index"] for r in rows if not (MIN_SHOT_DUR <= int(r["dur"]) <= MAX_SHOT_DUR)]
    if bad:
        print("★ 超出 4-15 秒硬限制的镜头: %s（不会落库）" % bad)
    if abs(s - src_dur) > 0.5:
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

def cmd_norm(work, only=None, dry=False):
    """S4.5 定稿清洗：删掉导演写进正文的制作说明（「替换为参考图…」「服装沿用原片」这类），
    并按 work/normalize.json 把造型措辞统一成一种写法。原件备份 .pre-norm.txt。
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
    out.append("")

    for r in rows:
        body = texts[r["index"]]
        # v1.3：按 ref.json 的 replace 列表做人物替换（支持多角色写多个），兼容旧的 role_name
        body = _apply_replace(body, _replace_names(work, role_name))
        body = body.replace("{{", "").replace("}}", "").replace("{", "").replace("}", "")
        out.append("### 第%d场｜%s｜原片 %.1f-%.1f 秒｜推荐时长 %d 秒"
                   % (r["index"], r["title"], r["t_start"], r["t_end"], r["dur"]))
        out.append(body)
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


def cmd_ref(work, image=None, replace=None, role_name=None):
    """登记人物替换：上传参考图（可选）+ 写入「原片角色 → @图片1」映射"""
    ref = read_json(wpath(work, "ref.json"), {}) or {}
    if image:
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
    write_json(wpath(work, "ref.json"), ref)
    print("人物替换已登记：%s → @图片1（参考图 %s / id=%s）"
          % ("、".join(mapping.keys()), ref.get("refName"), ref.get("referenceImageId")))
    print("提示：final_script 里出现这些名字（含 穿…的 / …女子 / 粉衣… 等变体）都会在 build 时并成 @图片1")
    return ref


# ---------------------------------------------------------------- S6 提交分镜与生成

def extract_task_id(resp):
    data = resp.get("data") or {}
    return (data.get("taskId") or data.get("id")
            or (data.get("videoReplica") or {}).get("taskId") or resp.get("taskId"))


def cmd_create(work, video_mid=None, ref_mid=None, name="小剧场复刻",
               model=DEFAULT_GEN_MODEL, ratio="720x1280"):
    """建复刻任务。video_mid 是输入视频的素材 id（字段名 videoId）；
    不传则用 `upload --kind video` 记在 source_meta.json 里的 videoId。
    参考图在建任务期不收，改由 submit 阶段通过 referenceImageIds + characterRefMapping 传入。"""
    if not video_mid:
        video_mid = (read_json(wpath(work, "source_meta.json"), {}) or {}).get("videoId")
    if not video_mid:
        die("缺少源片素材 id：先跑 `upload <work> <源片> --kind video`，或传 --video")
    if not ref_mid:
        ref_mid = (read_json(wpath(work, "ref.json"), {}) or {}).get("referenceImageId")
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
        write_json(wpath(work, "ref.json"), {"referenceImageId": int(ref_mid)})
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
    shots = []
    for r in rows:
        body = read_text(wpath(work, "judge", "shot%d" % r["index"], "final_script.txt")).strip()
        if not body:
            die("镜头 %d 缺少定稿脚本" % r["index"])
        body = _apply_replace(body, _replace_names(work, role_name))
        shots.append({
            "shotIndex": r["index"],
            "durationSec": int(r["dur"]),
            "script": body,
            "title": r["title"],
            "model": DEFAULT_GEN_MODEL,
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
        "storyboardModel": model or DEFAULT_GEN_MODEL,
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
    write_json(wpath(work, "segments.json"), got)
    total = sum(g["duration"] for g in got)
    print("\n共下载 %d 段，合计 %.3f 秒" % (len(got), total))
    return got


def cmd_concat(work, out, segments=None):
    segs = read_json(wpath(work, segments or "segments.json"), []) or []
    if len(segs) < 2:
        die("分段不足 2 个，先跑 material")
    lst = wpath(work, "concat_list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for s in segs:
            f.write("file '%s'\n" % os.path.abspath(s["file"]).replace("\\", "/"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", lst, "-c:v", "libx264", "-crf", "20", "-preset", "medium",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out])
    m = probe_media(out)
    print("成片: %s" % os.path.abspath(out))
    print("时长 %.3f 秒 / %sx%s / %s / 音轨 %s / %.1fMB"
          % (m["duration"], m["width"], m["height"], m["vcodec"],
             m["acodec"] or "无", os.path.getsize(out) / 1048576))
    return m


def cmd_verify(work, out):
    meta = read_json(wpath(work, "source_meta.json"), {})
    m = probe_media(out)
    src = float(meta.get("duration") or 0)
    print("源片: %.3f 秒 %sx%s %s" % (src, meta.get("width"), meta.get("height"),
                                     meta.get("acodec") or "无音轨"))
    print("成片: %.3f 秒 %sx%s %s" % (m["duration"], m["width"], m["height"],
                                     m["acodec"] or "无音轨"))
    diff = m["duration"] - src
    print("时长差: %+.3f 秒  %s" % (diff, "OK" if abs(diff) <= 0.5 else "★超出 0.5 秒"))
    if meta.get("height") and m["height"] and meta["height"] != m["height"]:
        print("★ 分辨率不一致")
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
    ap = argparse.ArgumentParser(prog="rc.py", description="小剧场复刻 v1.2 流水线（9 阶段）")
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
    p = sub.add_parser("build"); p.add_argument("work")
    p.add_argument("--role-name", default="围裙女子"); p.add_argument("--ref", default="摩西1")
    p.add_argument("--out-name", default="storyboard_final.txt")
    p = sub.add_parser("create"); p.add_argument("work")
    p.add_argument("--video"); p.add_argument("--ref-image"); p.add_argument("--name", default="小剧场复刻")
    p.add_argument("--model", default=DEFAULT_GEN_MODEL); p.add_argument("--ratio", default="720x1280")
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
    p = sub.add_parser("verify"); p.add_argument("work"); p.add_argument("--out", required=True)
    p = sub.add_parser("status"); p.add_argument("work")
    p = sub.add_parser("check"); p.add_argument("work")

    a = ap.parse_args()
    c = a.cmd
    if c == "init": cmd_init(a.work)
    elif c == "upload": cmd_upload(a.work, a.file, a.kind, a.name)
    elif c == "ref": cmd_ref(a.work, a.image, a.replace, a.role_name)
    elif c == "probe": cmd_probe(a.work, a.video, a.fps)
    elif c == "frames": cmd_frames(a.work, a.video, a.fps, a.width)
    elif c == "analyze": cmd_analyze(a.work, a.full, a.synth, a.batch, a.fps)
    elif c == "split": cmd_split(a.work, a.total, a.shots, a.plan, a.fps)
    elif c == "playbook": cmd_playbook(a.work, a.ref_image, a.desc, a.fps)
    elif c == "playbook-run": cmd_playbook_run(a.work, a.models, a.only)
    elif c == "deai": cmd_deai(a.work, a.only, a.force, a.model, a.max_rounds, a.below)
    elif c == "norm": cmd_norm(a.work, a.only, a.dry)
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
    elif c == "concat": cmd_concat(a.work, a.out, a.segments)
    elif c == "verify": cmd_verify(a.work, a.out)
    elif c == "status": cmd_status(a.work)
    elif c == "check": cmd_check(a.work)


if __name__ == "__main__":
    main()
