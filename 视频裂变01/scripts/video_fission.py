#!/usr/bin/env python3
"""
video_fission.py -- 视频随机裂变引擎

对每条源视频随机组合 8 种差异化手法，生成多个"指纹不同、观感正常"的副本。
8 种默认手法：画面锐化 / 缩放画面 / 视频加速 / 随机抽帧 / 掐头去尾 / 智能调色
              / 噪点注入 / 音频重构
1 种可选手法：开头钩子(hook，默认不启用，需 --effects 显式点名)

版本沿革：
- 2026-12-10 动感扫光(sweep)彻底移除，智能调色(color)转正；调色按原片 ±10% 封顶
- 2026-12-11 补上音频层与噪声层（对应平台第 4 层音频指纹、第 1 层像素指纹），
  缩放增加非对称变体；开头钩子作为可选的第 5 层（结构层）手段

依赖: ffmpeg + ffprobe (需在 PATH 中)

用法示例:
  python video_fission.py in.mp4 -o out/ -n 5
  python video_fission.py ./clips -o out/ -n 3 --seed 42 --recursive
  python video_fission.py in.mp4 -o out/ -n 2 --effects color,zoom,speed --dry-run
  python video_fission.py ./clips -o out/ -n 5 --drama-name "Gorda_y_Traicionada" --date-tag 261209 --variant-tag "视频裂变-SYY"

命名模板（v2.11，2026-12-14 用户定）:
  默认 {stem}_fission_{i:02d}{ext}
  drama/custom 模式: {类型}-{手法}-{剧名}-{日期}-{缩写}-{序号}.mp4
    variant_tag '视频裂变衍生-SYY' 按第一个 - 拆成 类型(最前) + 缩写(日期后)
  例: 视频裂变衍生-锐化+缩放+调色-东南亚小剧场-261214-SYY-01.mp4
  --no-effect-tag 可关掉手法段
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from naming import (build_fprefix_stem, build_stem, extract_keep_prefix,
                    extract_prefix, is_effect_tag, is_new_style, normalize_name,
                    parse_stem, split_variant, strip_keep_prefix, strip_prefix)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}
ALL_EFFECTS = ["sharpen", "zoom", "speed", "frame_drop", "trim", "color",
               "noise", "audio_remix"]
# 2026-12-10 用户定版: 动感扫光(sweep)彻底移除, 智能调色(color)转正为默认第 6 种手法
# 2026-12-11 用户要求把网上查到的其余有效手法全部并入:
#   noise(噪点注入) targeting 像素级哈希; audio_remix(音频重构) targeting 音频指纹
#   hook(开头钩子) 改结构特征, 会改变时长与叙事顺序, 默认不启用, 需显式点名
OPTIONAL_EFFECTS = ["hook"]
VALID_EFFECTS = list(ALL_EFFECTS) + OPTIONAL_EFFECTS

# 2026-12-11 用户定: 成片尺寸固定 720x1280, 不跟源片走、不留黑边、不允许非 1 的 SAR。
# 之前的问题: 1080x1920 的源片裂变后还是 1080x1920; zoom 的 scale+crop 没复位 SAR,
# 导致大量成片是 720x1280 但 SAR=993:992 / 6021:6016 这种补偿值, 播放器实际显示尺寸不是 720x1280。
TARGET_W, TARGET_H = 720, 1280
SIZE_NORMALIZE = (
    f"setsar=1,scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
    f"crop={TARGET_W}:{TARGET_H},setsar=1"
)

EFFECT_CN = {
    "sharpen": "画面锐化",
    "zoom": "缩放画面",
    "speed": "视频加速",
    "frame_drop": "随机抽帧",
    "trim": "掐头去尾",
    "color": "智能调色",
    "noise": "噪点注入",
    "audio_remix": "音频重构",
    "hook": "开头钩子",
}

# 2026-12-11 用户要求: 用了什么裂变手法必须写进文件名, 便于投放时一眼区分。
# 2026-12-14 用户二次确认: 用中文短名, 不用英文缩写; 多个手法用 effect_sep(默认 +)连接。
# 例: 东南亚小剧场-261214-视频裂变衍生-SYY-锐化+缩放+调色-01.mp4
EFFECT_TAG = {
    "sharpen": "锐化",
    "zoom": "缩放",
    "speed": "加速",
    "frame_drop": "抽帧",
    "trim": "掐头去尾",
    "color": "调色",
    "noise": "噪点",
    "audio_remix": "音频重构",
    "hook": "钩子",
}

# 中文手法名 -> 英文缩写, 供重命名旧成片时反查
EFFECT_TAG_BY_CN = {cn: EFFECT_TAG[k] for k, cn in EFFECT_CN.items()}

# 各手法参数范围: (mild, normal, strong) 三档; 每档为 (min, max)
# 调色(color)固定按 ±10% 取强档: brightness ±0.08, contrast/saturation 0.90~1.10, gamma 0.93~1.07
RANGES = {
    "sharpen_luma": [(0.3, 0.6), (0.5, 1.0), (0.8, 1.4)],
    "sharpen_chroma": [(0.1, 0.25), (0.15, 0.4), (0.25, 0.6)],
    "zoom": [(1.015, 1.04), (1.03, 1.08), (1.06, 1.14)],
    "speed": [(1.03, 1.07), (1.05, 1.12), (1.10, 1.20)],
    "drop_k": [(28, 45), (18, 30), (12, 22)],
    "trim_head": [(0.08, 0.25), (0.15, 0.5), (0.3, 0.8)],
    "trim_tail": [(0.08, 0.3), (0.15, 0.6), (0.3, 1.0)],
    # 调色: 亮度按原片平均亮度的相对百分比给(避免加法亮度把暗片提亮过头),
    # 其余为乘数, 整体控制在原片 ±10% 内
    "color_brightness_rel": [(0.03, 0.04), (0.04, 0.06), (0.05, 0.07)],
    "color_contrast": [(0.97, 1.03), (0.95, 1.05), (0.93, 1.07)],
    "color_saturation": [(0.96, 1.04), (0.93, 1.07), (0.90, 1.10)],
    "color_gamma": [(0.97, 1.03), (0.96, 1.04), (0.95, 1.05)],
    # 噪点注入: alls 是 0~100 的强度. 实测 alls=10 时 PSNR≈44.6dB(视觉无损),
    # alls=18 时 ≈38.8dB 开始出现可见颗粒. 三档都压在 40dB 以上, 只扰动像素不动观感
    "noise_alls": [(6, 9), (9, 12), (12, 16)],
    # 音频重构(默认手法): 目标改音频指纹, 但听感不能变差
    # EQ 低频与中高频反向给增益, 一个提一个降, 整体响度基本不变
    "audio_eq_low": [(0.8, 1.8), (1.5, 2.5), (2.0, 3.0)],
    "audio_reverb_delay": [(20, 32), (28, 40), (36, 48)],      # ms, 极短混响=房间感
    "audio_reverb_decay": [(0.10, 0.16), (0.14, 0.22), (0.18, 0.28)],
    "audio_pitch": [(0.003, 0.006), (0.005, 0.010), (0.008, 0.015)],  # 变调比例, 1% ≈ 17 音分
    "audio_noise_amp": [(0.003, 0.005), (0.004, 0.007), (0.006, 0.009)],  # 底噪振幅, 约 -44~-49dBFS
    # 开头钩子(可选): 从主体 15%~40% 处取 1.5~2.5 秒前置, 改写视频结构特征
    "hook_pos": [(0.15, 0.30), (0.18, 0.34), (0.20, 0.40)],
    "hook_len": [(1.2, 1.8), (1.5, 2.2), (1.8, 2.6)],
}
STRENGTH_IDX = {"mild": 0, "normal": 1, "strong": 2}

# 调色亮度预算: 用户红线是成品相对原片 ±10%。缩放/裁剪/掐头去尾本身会带来 ±2.3% 的
# 内容亮度变化(实测), 再留测量误差, 调色自身只给 7%, 合计稳在 10% 内。
COLOR_LUMA_BUDGET = 0.07


def run(cmd: list[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    if capture:
        return subprocess.run(cmd, check=check, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return subprocess.run(cmd, check=check)


def probe(video: Path) -> dict[str, Any]:
    """读取视频宽高、时长、帧率、是否有音轨。"""
    cp = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,duration",
        "-show_entries", "format=duration",
        "-of", "json", str(video),
    ], capture=True)
    data = json.loads(cp.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    w = int(stream.get("width") or 0)
    h = int(stream.get("height") or 0)
    fps = str(stream.get("r_frame_rate") or "30/1")
    duration = float(stream.get("duration") or 0) or float((data.get("format") or {}).get("duration") or 0)
    if not w or not h:
        raise ValueError(f"无法探测视频尺寸: {video}")
    audio_cp = run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=index,sample_rate", "-of", "json", str(video),
    ], capture=True)
    audio_streams = json.loads(audio_cp.stdout or "{}").get("streams") or []
    has_audio = bool(audio_streams)
    # 音频重构的变调要靠 asetrate 改采样率再拉回, 必须知道原采样率
    try:
        sample_rate = int(audio_streams[0].get("sample_rate") or 0) if has_audio else 0
    except (TypeError, ValueError):
        sample_rate = 0
    if has_audio and not sample_rate:
        sample_rate = 44100
    # 全片逐帧平均亮度(0~255), 供调色按"相对原片百分比"计算亮度偏移
    # 必须覆盖全片: 前 N 帧或每秒抽样都会因片头黑/白场与亮度波动产生 5%~30% 的估算偏差,
    # 预算按错基准算会导致成品实际亮度变化破线
    luma_cp = run([
        "ffmpeg", "-hide_banner", "-loglevel", "info", "-i", str(video),
        "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
        "-f", "null", "-",
    ], capture=True, check=False)
    luma_vals = [float(v) for v in re.findall(r"YAVG=([0-9.]+)", luma_cp.stdout or "")]
    luma = sum(luma_vals) / len(luma_vals) if luma_vals else 128.0
    return {"w": w, "h": h, "fps": fps, "duration": duration, "has_audio": has_audio,
            "sample_rate": sample_rate, "luma": luma}


def pick(rng: random.Random, key: str, strength: str) -> float:
    lo, hi = RANGES[key][STRENGTH_IDX[strength]]
    return rng.uniform(lo, hi)


def build_combo_schedule(rng: random.Random, effects: list[str],
                         max_effects: int) -> list[tuple[str, ...]]:
    """枚举本批次可用的手法组合, 打乱后作为整批的分配表。

    用户 2026-12-11 要求: 同一批里不能所有视频都用同一套手法, 必须多种组合并存,
    且每条至少两种手法。纯随机抽样做不到这点 —— 8 种手法、每条抽 2~3 种时
    60 条里必然出现大量重复组合(实测 60 条只有 51 种, 最多一组重复 3 次)。
    改成先枚举全部组合再打乱轮发, 批内组合不重复, 直到组合池用尽才回到开头。

    组合池大小: 8 手法 max3 = C(8,2)+C(8,3) = 28+56 = 84 种, 足够覆盖常规批量。
    """
    from itertools import combinations

    upper = min(max_effects, len(effects))
    combos: list[tuple[str, ...]] = []
    for n in range(2, upper + 1):
        combos.extend(combinations(effects, n))
    if not combos:  # 只启用 1 种手法时兜底
        combos = [(e,) for e in effects]
    combos = list(combos)
    rng.shuffle(combos)
    return combos


def make_plan(rng: random.Random, effects: list[str], max_effects: int, strength: str,
              info: dict[str, Any],
              forced: tuple[str, ...] | None = None) -> dict[str, Any]:
    """为单个变体生成手法子集 + 随机参数。每条至少 2 种手法(用户 2026-12-09 要求)。

    forced 是本批分配表给出的一组手法(见 build_combo_schedule), 保证整批不雷同;
    该组里有本片用不了的手法(如无音轨时的音频重构)会被剔掉, 再随机补齐到 2 种。
    """
    # 无音轨的素材抽到音频重构等于白占一个手法名额, 直接从池子里去掉
    pool = [e for e in effects if e != "audio_remix" or info["has_audio"]]
    if not pool:
        pool = list(effects)
    upper = min(max_effects, len(pool))
    lower = min(2, upper)  # 至少 2 种; 若用户只启用 1 种则按 1 种处理
    if forced:
        chosen = [e for e in forced if e in pool]
        if len(chosen) < lower:  # 被剔掉后不够 2 种, 用池里没用过的补上
            rest = [e for e in pool if e not in chosen]
            rng.shuffle(rest)
            chosen += rest[:max(lower - len(chosen), 0)]
    else:
        n_effects = rng.randint(lower, upper)
        chosen = rng.sample(pool, n_effects)
    if not info["has_audio"] and "audio_remix" in chosen:
        chosen.remove("audio_remix")
    plan: dict[str, Any] = {"effects": chosen, "params": {}}
    p = plan["params"]
    # 尺寸固定 720x1280, zoom 的放大/裁切都按目标尺寸算, 不按源片
    w, h, d = TARGET_W, TARGET_H, info["duration"]

    if "sharpen" in chosen:
        p["sharpen_luma"] = round(pick(rng, "sharpen_luma", strength), 2)
        p["sharpen_chroma"] = round(pick(rng, "sharpen_chroma", strength), 2)
    if "zoom" in chosen:
        z = pick(rng, "zoom", strength)
        # 35% 概率走非对称缩放: X/Y 比例各偏 1.5%, 让 pHash 的网格重采样错位
        # 观感上只是轻微横向/纵向拉伸, 肉眼察觉不到
        if rng.random() < 0.35:
            zx = z * rng.uniform(0.985, 1.015)
            zy = z * rng.uniform(0.985, 1.015)
        else:
            zx = zy = z
        sw = max(int(w * zx) // 2 * 2, w + 2)
        sh = max(int(h * zy) // 2 * 2, h + 2)
        p["zoom_scale"] = f"{sw}:{sh}"
        p["zoom_crop"] = f"{w}:{h}:{rng.randint(0, sw - w)}:{rng.randint(0, sh - h)}"
    if "speed" in chosen:
        p["speed"] = round(pick(rng, "speed", strength), 4)
    if "frame_drop" in chosen:
        p["drop_k"] = rng.randint(*RANGES["drop_k"][STRENGTH_IDX[strength]])
        p["drop_phase"] = rng.randint(0, p["drop_k"] - 1)
    if "trim" in chosen:
        head = min(pick(rng, "trim_head", strength), max(d - 1.0, 0.1))
        tail = min(pick(rng, "trim_tail", strength), max(d - head - 0.5, 0.1))
        p["trim_start"] = round(head, 2)
        p["trim_end"] = round(max(d - tail, head + 0.3), 2)
    if "color" in chosen:
        # 调色固定用强档, 整体亮度变化硬限原片 ±10%
        # 亮度按原片平均亮度的相对百分比换算成 eq 的加法量, 避免暗片被提亮过头
        rel = pick(rng, "color_brightness_rel", "strong")
        if rng.random() < 0.5:
            rel = -rel
        contrast = pick(rng, "color_contrast", "strong")
        gamma = pick(rng, "color_gamma", "strong")
        budget = COLOR_LUMA_BUDGET  # 留给 clip 的余量已扣除
        luma_n = min(max(info["luma"] / 255.0, 0.02), 1.0)
        # ffmpeg eq 的亮度近似: L' = L^(1/gamma)*contrast + 0.5*(1-contrast) + brightness
        # 只给 brightness 设定相对比例不够: gamma/contrast 也会推高或压低均值, 叠加后会突破 10%
        base = (luma_n ** (1.0 / gamma)) * contrast + 0.5 * (1.0 - contrast)
        off = base - luma_n
        if abs(off) >= budget * luma_n:
            # 光 gamma+contrast 就已经超预算 -> 全部拉回中性, 只留 brightness
            contrast, gamma = 1.0, 1.0
            off = 0.0
        want = rel * luma_n
        # 与已有偏移同号时剩余额度要扣掉, 反号时可叠加
        room = budget * luma_n - abs(off) if off * want >= 0 else budget * luma_n + abs(off)
        b = (1 if want >= 0 else -1) * min(abs(want), max(room, 0.0))
        p["brightness_rel"] = round(b / luma_n, 3)
        p["brightness"] = round(b, 4)
        p["contrast"] = round(contrast, 3)
        p["saturation"] = round(pick(rng, "color_saturation", "strong"), 3)
        p["gamma"] = round(gamma, 3)
    if "noise" in chosen:
        p["noise_alls"] = rng.randint(*RANGES["noise_alls"][STRENGTH_IDX[strength]])
        p["noise_seed"] = rng.randint(0, 2**31 - 1)
    if "audio_remix" in chosen and info["has_audio"]:
        # 三段: EQ 反向增益(改频谱包络) + 极短混响(改衰减尾巴) + 变调不变速(移频)
        low_g = pick(rng, "audio_eq_low", strength) * (1 if rng.random() < 0.5 else -1)
        high_g = -low_g * rng.uniform(0.4, 0.8)   # 与低频反向, 抵消响度变化
        p["audio_eq_low"] = round(low_g, 2)
        p["audio_eq_high"] = round(high_g, 2)
        p["audio_reverb_delay"] = int(pick(rng, "audio_reverb_delay", strength))
        p["audio_reverb_decay"] = round(pick(rng, "audio_reverb_decay", strength), 2)
        k = 1.0 + pick(rng, "audio_pitch", strength)
        if rng.random() < 0.5:
            k = 1.0 - (k - 1.0)
        p["audio_pitch"] = round(k, 5)
        p["audio_noise_amp"] = round(pick(rng, "audio_noise_amp", strength), 4)
    if "hook" in chosen:
        # 钩子段从主体区间内部取, 避开片头黑场与片尾字幕; 长度不超过主体的 25%
        s = p.get("trim_start", 0.0)
        e = p.get("trim_end", d)
        span = max(e - s, 1.0)
        hl = min(pick(rng, "hook_len", strength), span * 0.25)
        hs = s + span * pick(rng, "hook_pos", strength)
        hs = max(s, min(hs, e - hl - 0.1))
        p["hook_start"] = round(hs, 2)
        p["hook_end"] = round(min(hs + hl, e - 0.05), 2)
    return plan


def build_command(src: Path, dst: Path, plan: dict[str, Any], info: dict[str, Any],
                  crf: int, preset: str) -> list[str]:
    p = plan["params"]
    chosen = plan["effects"]
    has_hook = "hook" in chosen
    sr = int(info.get("sample_rate") or 44100)

    # ---------- 视频滤镜链 ----------
    # hook 要把钩子段拼到主体前面, 其它滤镜都作用在拼接结果上, 所以它单独在最前面处理
    vfs: list[str] = []
    if "trim" in chosen and not has_hook:
        vfs.append(f"trim=start={p['trim_start']}:end={p['trim_end']},setpts=PTS-STARTPTS")
    # 尺寸归一放在裁剪之后: 只处理保留下来的帧。所有成片从这里起就是 720x1280、SAR=1
    vfs.append(SIZE_NORMALIZE)
    # 抽帧: 只删掉每 K 帧中的 1 帧(相位随机), 保留其余; 然后按帧率重排时间戳
    # 注意 not(mod(n,K)) 是"每 K 帧只留 1 帧"(画面几乎全丢), 这里必须用 not(eq(mod(n,K),phase))
    drop_ratio = 1.0
    if "frame_drop" in chosen:
        k = p["drop_k"]
        vfs.append(f"select='not(eq(mod(n\\,{k})\\,{p['drop_phase']}))',setpts=N/FRAME_RATE/TB")
        drop_ratio = k / (k - 1)  # 删帧后视频变短, 音频按同比例提速以对齐
    speed_ratio = 1.0
    if "speed" in chosen:
        speed_ratio = p["speed"]
        vfs.append(f"setpts={1.0 / speed_ratio:.6f}*PTS")
    if "zoom" in chosen:
        # 放大再裁回目标尺寸; setsar=1 不能省, 否则 scale 为保持显示比例会写入补偿性 SAR
        # 旧清单的 params 可能按源片尺寸算(如 1080x1920), 与当前目标尺寸不符时按比例重算,
        # 否则 fix_color_luma 重放旧参数会裁出非 720x1280 或直接报错
        zs, zc = str(p.get("zoom_scale", "")), str(p.get("zoom_crop", ""))
        try:
            sw, sh = (int(x) for x in zs.split(":"))
            cw, ch = (int(x) for x in zc.split(":")[:2])
        except (ValueError, KeyError, TypeError):
            sw, sh, cw, ch = TARGET_W + 28, TARGET_H + 74, TARGET_W, TARGET_H
            p["zoom_scale"] = f"{sw}:{sh}"
            p["zoom_crop"] = f"{TARGET_W}:{TARGET_H}:14:37"
        if (cw, ch) != (TARGET_W, TARGET_H):
            zx, zy = sw / max(cw, 1), sh / max(ch, 1)
            sw = max(int(TARGET_W * zx) // 2 * 2, TARGET_W + 2)
            sh = max(int(TARGET_H * zy) // 2 * 2, TARGET_H + 2)
            p["zoom_scale"] = f"{sw}:{sh}"
            p["zoom_crop"] = (f"{TARGET_W}:{TARGET_H}:"
                              f"{(sw - TARGET_W) // 2}:{(sh - TARGET_H) // 2}")
        vfs.append(f"scale={p['zoom_scale']},crop={p['zoom_crop']},setsar=1")
    if "color" in chosen:
        vfs.append(
            f"eq=brightness={p['brightness']}:contrast={p['contrast']}:"
            f"saturation={p['saturation']}:gamma={p['gamma']}"
        )
    if "sharpen" in chosen:
        vfs.append(f"unsharp=5:5:{p['sharpen_luma']}:5:5:{p['sharpen_chroma']}")
    if "noise" in chosen:
        # allf=t+u: 时间抖动 + 空间均匀, 避免出现规则纹理被反查
        vfs.append(f"noise=alls={p['noise_alls']}:allf=t+u:all_seed={p['noise_seed']}")

    cmd: list[str] = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]

    fc: list[str] = []
    if has_hook:
        # 主体段(或整片) 与钩子段各自成流, 拼接后再走其余滤镜
        if "trim" in chosen:
            fc.append(f"[0:v]trim=start={p['trim_start']}:end={p['trim_end']},"
                      f"setpts=PTS-STARTPTS[vmain]")
        else:
            fc.append("[0:v]setpts=PTS-STARTPTS[vmain]")
        fc.append(f"[0:v]trim=start={p['hook_start']}:end={p['hook_end']},"
                  f"setpts=PTS-STARTPTS[vhook]")
        fc.append("[vhook][vmain]concat=n=2:v=1:a=0[vcat]")
        vsrc = "[vcat]"
    else:
        vsrc = "[0:v]"

    # 2026-12-18 用户要求尺寸"定死" 720x1280。链尾再兜一次归一:
    # 前面 zoom/noise/unsharp/eq 任何一步若改动帧尺寸或写回补偿 SAR, 这里全部纠正回来。
    # 之前的坑: 链尾只 setsar=1, 像素尺寸没锁; 一旦某手法把帧改成非 720x1280, 成片就漏出去了。
    vfs.append(SIZE_NORMALIZE)
    vchain = ",".join(vfs)
    fc.append(f"{vsrc}{vchain},setsar=1,format=yuv420p[vout]" if vchain
              else f"{vsrc}setsar=1,format=yuv420p[vout]")

    if info["has_audio"]:
        asrc = "[0:a]"
        if has_hook:
            if "trim" in chosen:
                fc.append(f"[0:a]atrim=start={p['trim_start']}:end={p['trim_end']},"
                          f"asetpts=PTS-STARTPTS[amain]")
            else:
                fc.append("[0:a]asetpts=PTS-STARTPTS[amain]")
            fc.append(f"[0:a]atrim=start={p['hook_start']}:end={p['hook_end']},"
                      f"asetpts=PTS-STARTPTS[ahook]")
            fc.append("[ahook][amain]concat=n=2:v=0:a=1[acat]")
            asrc = "[acat]"

        afs: list[str] = []
        if "trim" in chosen and not has_hook:
            afs.append(f"atrim=start={p['trim_start']}:end={p['trim_end']},asetpts=PTS-STARTPTS")
        # 加速 + 抽帧缩短的视频都要让音频同步提速, 否则音画错位
        combined = speed_ratio * drop_ratio
        if abs(combined - 1.0) > 1e-4:
            afs.append(f"atempo={combined:.4f}")

        if "audio_remix" in chosen:
            k = p["audio_pitch"]
            # 变调不变速: asetrate 改"采样率标签"使音高变化, aresample 拉回原采样率,
            # atempo 反向补偿时长, 结果音画同步但音色变了, 频谱峰值整体位移
            if abs(k - 1.0) > 1e-4:
                afs.append(f"asetrate={int(round(sr * k))},aresample={sr},"
                           f"atempo={1.0 / k:.6f}")
            # EQ 一个提一个降, 改频谱包络不改响度; 极短混响改衰减尾巴
            afs.append(f"equalizer=f=120:t=q:w=0.7:g={p['audio_eq_low']:.2f}")
            afs.append(f"equalizer=f=3600:t=q:w=1:g={p['audio_eq_high']:.2f}")
            afs.append(f"aecho=0.8:0.85:{p['audio_reverb_delay']}:{p['audio_reverb_decay']:.2f}")
            # 软限幅: EQ 正增益会把峰值顶上去, 原片峰值本来就高的素材会削波变破音
            # limit=0.97 ≈ -0.27dB, level=false 保持原电平不做自动增益
            afs.append("alimiter=limit=0.97:level=false")
            achain = ",".join(afs)
            fc.append(f"{asrc}{achain}[abase]" if achain else f"{asrc}anull[abase]")
            # 底噪: pink noise 接近磁带/机房底噪, 振幅控制在 -44~-49dBFS, 只干扰频谱峰值
            noise_d = max(info["duration"] + 10.0, 20.0)
            fc.append(f"anoisesrc=d={noise_d:.2f}:c=pink:r={sr}:a={p['audio_noise_amp']}[nz]")
            # normalize=0 必须关: 否则 amix 会把原声降到一半, 人声明显变小
            fc.append("[abase][nz]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            achain = ",".join(afs)
            fc.append(f"{asrc}{achain}[aout]" if achain else f"{asrc}anull[aout]")

    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]"]
    if info["has_audio"]:
        cmd += ["-map", "[aout]"]
    else:
        cmd += ["-an"]
    cmd += [
        # -s 在编码器层再锁一次尺寸: 即使滤镜链被改坏, 解码器输出也会被硬缩放到 720x1280
        "-s", f"{TARGET_W}x{TARGET_H}",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-c:a", "aac", "-b:a", "160k" if info["has_audio"] else "0",
        "-movflags", "+faststart", "-pix_fmt", "yuv420p", str(dst),
    ]
    return cmd


def collect_inputs(raw: list[str], recursive: bool) -> list[Path]:
    out: list[Path] = []
    for item in raw:
        p = Path(item)
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            out.append(p)
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            out.extend(f for f in it if f.is_file() and f.suffix.lower() in VIDEO_EXTS)
        else:
            print(f"[警告] 跳过无效输入: {item}", file=sys.stderr)
    return sorted(set(out))


def probe_size(p: Path) -> tuple[int, int, str]:
    """读视频首路流的 宽/高/SAR。失败返回 (0, 0, '')。"""
    try:
        cp = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                  "-show_entries", "stream=width,height,sample_aspect_ratio",
                  "-of", "csv=p=0", str(p)], capture=True, check=False)
        parts = (cp.stdout or "").strip().split(",")
        if len(parts) < 2:
            return 0, 0, ""
        return (int(parts[0]), int(parts[1]),
                parts[2].strip() if len(parts) > 2 else "")
    except Exception:  # noqa: BLE001
        return 0, 0, ""


def is_size_ok(p: Path) -> bool:
    """成片尺寸硬校验: 必须 720x1280 且 SAR=1:1。

    2026-12-18 用户定: 尺寸是死规矩, 不合格的成片一律当失败处理, 不能混进交付目录。
    """
    w, h, sar = probe_size(p)
    return (w, h) == (TARGET_W, TARGET_H) and sar in ("1:1", "0:1", "N/A", "")


def is_valid_video(p: Path) -> bool:
    """文件存在、ffprobe 能读出时长、且尺寸合规, 才算有效成品(用于断点续跑跳过)。"""
    if not p.exists() or p.stat().st_size == 0:
        return False
    try:
        cp = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "csv=p=0", str(p)], capture=True, check=False)
        if not (cp.returncode == 0 and bool((cp.stdout or "").strip())):
            return False
        return is_size_ok(p)
    except Exception:  # noqa: BLE001
        return False


def backfill_reused(old: dict[str, Any], new: dict[str, Any]) -> None:
    """续跑时 reused 记录只写了 output, 用旧清单里同文件名记录的 effects/params 补回。

    不补的话, 二次 --skip-existing 跑完清单里的手法就丢了, 后面
    fix_color_luma.py 找不到哪些条做过调色。
    """
    index: dict[str, dict[str, Any]] = {}
    for recs in old.values():
        for r in recs:
            if isinstance(r, dict) and "output" in r:
                index[Path(str(r["output"])).name] = r
    for recs in new.values():
        for r in recs:
            if r.get("status") != "reused" or "effects" in r:
                continue
            src_rec = index.get(Path(str(r["output"])).name)
            if src_rec:
                if "effects" in src_rec:
                    r["effects"] = src_rec["effects"]
                if "params" in src_rec:
                    r["params"] = src_rec["params"]


def find_existing(dst_dir: Path, drama: str, idx: int, suffix: str,
                  region: str = "") -> Path | None:
    """断点续跑时找同编号的已有成品（类型-手法-剧名-日期-缩写-序号[-国内/国外]）。

    手法段随 seed 变化, 不能按完整名字找; 按「含剧名段 + 结尾编号(+地区)」兜住,
    旧格式(剧名在开头)也认。
    """
    mid = f"-{drama}-"
    try:
        names = os.listdir(dst_dir)
    except OSError:
        return None
    for fn in sorted(names):
        if not fn.endswith(suffix):
            continue
        stem_part = fn[:-len(suffix)]
        m = re.search(r"-(\d+)(?:-([^-]+))?$", stem_part)
        if not m or int(m.group(1)) != idx:
            continue
        found_region = m.group(2) or ""
        if found_region != region:
            continue
        if mid in fn or fn.startswith(f"{drama}-"):
            p = dst_dir / fn
            if is_valid_video(p):
                return p
    return None


def fission_one(src: Path, dst_dir: Path, count: int, rng: random.Random,
                effects: list[str], max_effects: int, strength: str,
                crf: int, preset: str, dry_run: bool, drama: str,
                date_tag: str = "", variant_tag: str = "视频裂变衍生-SYY",
                offset: int = 0, skip_existing: bool = False,
                tag_effects: bool = True, effect_sep: str = "+",
                combos: list[tuple[str, ...]] | None = None,
                regions: list[str] | None = None,
                name_style: str = "standard") -> list[dict[str, Any]]:
    """combos: 本片每个变体预先分配好的手法组合(来自整批分配表), 保证批内不雷同。

    standard (v2.18): 类型-手法-剧名-日期-缩写-序号[-国内/国外].mp4
    fprefix  (视频裂变01): {类型}-{剧名}-{日期}裂变-syy-序号[-国内/国外].mp4（不带 f-编号）
    regions: 每个变体裂一次, 再复制成 国内/国外 两份带不同后缀的文件(内容相同)。
    """
    info = probe(src)
    records: list[dict[str, Any]] = []
    dst_dir.mkdir(parents=True, exist_ok=True)
    suffix = src.suffix.lower()
    region_list = regions or [""]
    # 2026-12-18: 每个源视频自带 f-<数字> 前缀，原样保留到成片名最前面
    src_prefix = extract_prefix(src.name)
    for i in range(1, count + 1):
        forced = combos[i - 1] if combos and i - 1 < len(combos) else None
        plan = make_plan(rng, effects, max_effects, strength, info, forced)
        idx = offset + i
        tag = effect_sep.join(EFFECT_TAG[e] for e in plan["effects"]) if tag_effects else ""
        if name_style == "fprefix":
            keep = strip_keep_prefix(drama or extract_keep_prefix(src.name))
            targets = [dst_dir / f"{build_fprefix_stem(keep, date_tag, idx, region=r)}{suffix}"
                       for r in region_list]
        else:
            targets = [dst_dir / f"{build_stem(drama, date_tag, variant_tag, tag, idx, region=r, prefix=src_prefix)}{suffix}"
                       for r in region_list]
        # 断点续跑: 同编号(同地区)已有成品则跳过, 不重复生成
        if skip_existing and not dry_run:
            found = [find_existing(dst_dir, drama, idx, suffix, region=r) for r in region_list]
            if all(f is not None for f in found):
                for f in found:
                    records.append({"output": str(f), "status": "reused"})
                print(f"[跳过] {found[0].name} 已存在")
                continue
        cmd = build_command(src, targets[0], plan, info, crf, preset)
        if dry_run:
            print(" ".join(cmd))
            for t in targets[1:]:
                print(f"[复制] {targets[0].name} -> {t.name}")
        else:
            cp = run(cmd, capture=True, check=False)
            if cp.returncode != 0:
                print(f"[失败] {targets[0].name}: {cp.stderr.strip()[-500:]}", file=sys.stderr)
                continue
            # 2026-12-18 尺寸硬校验: 生成后立刻核 720x1280 + SAR 1:1, 不合格直接删掉算失败
            # 注意顺序: 先核主成品, 通过后再复制到其它地区, 否则会读到还没复制出来的空文件
            if not is_size_ok(targets[0]):
                w, h, sar = probe_size(targets[0])
                print(f"[尺寸不合格] {targets[0].name}: {w}x{h} SAR={sar or '?'} "
                      f"(要求 {TARGET_W}x{TARGET_H} SAR=1:1), 已删除", file=sys.stderr)
                for t in targets:
                    try:
                        t.unlink()
                    except OSError:
                        pass
                continue
            for t in targets[1:]:
                shutil.copy2(targets[0], t)
        for t in targets:
            records.append({
                "output": str(t),
                "effects": [EFFECT_CN[e] for e in plan["effects"]],
                "params": plan["params"],
            })
        print(f"[OK] {', '.join(t.name for t in targets)}  <-  {', '.join(EFFECT_CN[e] for e in plan['effects'])}")
    return records


# 文件名里的元数据段: 出现在剧名前后的都要剥掉, 否则会生成 'US'/'国外'/'LYJ' 这类垃圾文件夹
_LEAD_NOISE = {"us", "英语", "英文"}
_EDGE_NOISE = {"us", "英语", "英文", "国外", "国内", "原片", "原片顺剪", "切片", "混剪",
               "免费", "小剧场", "fb扒素材", "扒素材"}
_DATE_RE = re.compile(r"^\d{6}$|^\d{8}$")


def _strip_edge_noise(tokens: list[str]) -> list[str]:
    out = list(tokens)
    while out and out[0].lower() in _LEAD_NOISE:
        out.pop(0)
    while out and out[-1].lower() in _EDGE_NOISE:
        out.pop()
    return out


def extract_drama(filename: str) -> str:
    """从素材文件名提取剧名。

    素材来自素材库, 命名相当混乱, 按以下优先级处理:
      1) 上传人-drama-<编号>-...        -> 'drama-<编号>'
      2) 上传人-<32位哈希>.mp4          -> '上传人-哈希前8位'
      3) 含 6/8 位日期段(含自家裂变成品) -> 第一个日期段之前的所有段拼成剧名,
         并剥掉首尾的 US/英语/国外/切片 等元数据段
         例: 苏月圆-Nora's…-261210-视频裂变衍生-SYY-01 -> 'Nora's…'
             唐冬欢-US-Stop pretending…-国外-261125-tdh (5) -> 'Stop pretending…'
      4) 无日期段: 取上传人之后第一个非元数据段; 段数很少时整段保留
         例: 卢玉建-ADX-BS-01A -> 'ADX-BS-01A'
             俞少云-天才崛起的电台-小剧场-1.2倍速-24 -> '天才崛起的电台'

    文件名末尾的 `_08100840` 这类库内副本编号先剥掉; 返回前统一过
    normalize_name: 下划线还原为空格。
    真正无法从名字判断的(如同一剧的两种外文写法), 用 --drama-map 覆盖。
    """
    stem = Path(filename).stem
    stem = re.sub(r"_\d{8}$", "", stem)
    had_prefix = bool(extract_prefix(stem))
    stem = strip_prefix(stem)   # 剥掉 f-<数字> 前缀，避免剧名被截成 "f"
    # v2.11 新格式自家成片: 类型-手法-剧名-日期-缩写-序号 → 直接按结构取剧名
    if is_new_style(stem):
        parsed = parse_stem(stem)
        if parsed and parsed.get("drama"):
            return normalize_name(parsed["drama"])
    parts = [p.strip() for p in stem.split("-") if p.strip()]
    if not parts:
        return normalize_name(stem)
    # 上传人-drama-<编号>
    if len(parts) >= 3 and parts[1].lower() == "drama" and parts[2].isdigit():
        return normalize_name(f"drama-{parts[2]}")
    # 上传人-<32位哈希>
    if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{32}", parts[1]):
        return normalize_name(f"{parts[0]}-{parts[1][:8]}")
    # 2026-12-18: 下载文件名已去掉上传人前缀, 剧名从第 1 段起算；
    # 若遇带上传人的旧素材(第 1 段后紧跟 8 位日期/衍生标记/已知手写上传人名), 跳过第 1 段。
    start = 0
    # 带 f-<数字> 前缀的源: 前缀已替代上传人位置，第 1 段就是剧名，不跳
    if not had_prefix and len(parts) >= 2 and (
            _DATE_RE.match(parts[1]) or
            parts[1].startswith("视频裂变衍生") or
            parts[1].startswith("爆款衍生") or
            re.fullmatch(r"\d{8}", parts[1])):
        # 第一段像“上传人”(2~4字纯中文/短英文名)才跳过，否则它就是剧名
        if re.fullmatch(r"[\u4e00-\u9fff]{2,4}|[A-Za-z]{2,8}", parts[0]):
            start = 1
    # 找第一个日期段/衍生标记, 之前的都算剧名
    cut = None
    for i, p in enumerate(parts[start:], start):
        if _DATE_RE.match(p) or p.startswith("视频裂变衍生") or p.startswith("爆款衍生"):
            cut = i
            break
    if cut is not None and cut > start:
        tokens = parts[start:cut]
        if not had_prefix:
            tokens = _strip_edge_noise(tokens)   # 无前缀的历史素材继续剥元数据噪声
        # 2026-12-18: 剥掉素材库自带的长数字 ID 段（如 110060000000027），它不是剧名
        tokens = [t for t in tokens if not re.fullmatch(r"\d{6,}", t)]
        if tokens:
            return normalize_name("-".join(tokens))
    # 无日期: 段数很少时整段当剧名(如 ADX-BS-01A), 否则取第一段有效内容
    tail = [p for p in parts[start:] if p.lower() not in _EDGE_NOISE]
    if tail and (len(parts) - start <= 3 or
                 (len(parts) - start <= 4 and all(len(t) <= 12 for t in tail))):
        return normalize_name(re.sub(r"\s*\(\d+\)$", "", "-".join(tail)))
    if tail:
        return normalize_name(re.sub(r"\s*\(\d+\)$", "", tail[0]))
    return normalize_name(re.sub(r"\s*\(\d+\)$", "", stem))


def load_drama_map(path: Path | None) -> dict[str, str]:
    """读取按文件指定剧名的映射, 返回 {源文件名: 剧名}。

    用途: 文件名里没有剧名(如 黄楚楚-<哈希>.mp4、ETop-drama-1208-14.mp4)时,
    靠自动提取会生成一堆碎文件夹, 由用户给出归并规则。
    key 支持完整文件名(含扩展名)或不含扩展名的 stem。
    """
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"[错误] 剧名映射文件无法读取: {path} ({exc})")
    mapping: dict[str, str] = {}
    for k, v in data.items():
        if not isinstance(v, str) or not v.strip():
            continue
        mapping[k] = normalize_name(v)
        mapping[Path(k).stem] = normalize_name(v)
    return mapping


def assign_names(inputs: list[Path], name_mode: str, drama_name: str | None,
                 date_tag: str, variant_tag: str, count: int,
                 drama_map: dict[str, str] | None = None,
                 name_style: str = "standard") -> dict[str, tuple[str, int]]:
    """为每个源文件生成 (输出基名, 起始编号偏移)。

    返回 {源文件绝对路径: (基名, offset)}。offset 让同一剧名的多条素材
    裂变编号连续累加: 第 1 条素材 -01..-05, 第 2 条 -06..-10, 依此类推。
    剧名优先级: drama_map(按文件名) > drama_name > 自动提取。
    """
    names: dict[str, tuple[str, int]] = {}
    drama_offsets: dict[str, int] = {}
    dmap = drama_map or {}

    if name_style == "fprefix":
        # 每条源保留「类型+剧名」（f-编号丢弃）；同保留段的多条源共用一条编号序列，
        # 按顺序接着编，避免不同源撞出同一个文件名互相覆盖（2026-12-29 用户定）
        keep_offsets: dict[str, int] = {}
        for src in inputs:
            keep = strip_keep_prefix(dmap.get(src.name) or dmap.get(src.stem)
                                     or extract_keep_prefix(src.name))
            if not keep:
                keep = normalize_name(drama_name or src.stem)
            keep = normalize_name(keep)
            off = keep_offsets.get(keep, 0)
            names[str(src)] = (keep, off)
            keep_offsets[keep] = off + count
        return names

    if name_mode == "drama":
        for src in inputs:
            mapped = dmap.get(src.name) or dmap.get(src.stem)
            if mapped:
                drama = mapped
            elif drama_name is not None:
                drama = normalize_name(drama_name)
            else:
                drama = extract_drama(src.name)
            offset = drama_offsets.get(drama, 0)
            names[str(src)] = (drama, offset)
            drama_offsets[drama] = offset + count
        return names

    if name_mode == "custom":
        # 单一剧名给所有素材(用户显式指定 --drama-name 且未用 per-file)
        drama = normalize_name(drama_name) if drama_name else "未命名"
        for i, src in enumerate(inputs):
            names[str(src)] = (drama, i * count)
        return names

    # 默认模式: 用源文件名做基名, 各自从 1 开始
    for src in inputs:
        names[str(src)] = (normalize_name(src.stem), 0)
    return names


def main() -> int:
    ap = argparse.ArgumentParser(
        description="视频裂变: 8 种默认手法随机组合生成差异化副本"
                    f"（另有可选 {','.join(OPTIONAL_EFFECTS)} 需显式点名）")
    ap.add_argument("inputs", nargs="+", help="视频文件或目录")
    ap.add_argument("-o", "--output-dir", required=True, help="输出目录")
    ap.add_argument("-n", "--count", type=int, default=3, help="每条源视频生成几个变体 (默认 3)")
    ap.add_argument("--seed", type=int, default=None, help="随机种子, 用于复现")
    ap.add_argument("--effects", default=",".join(ALL_EFFECTS),
                    help=f"启用的手法, 逗号分隔 (默认全部: {','.join(ALL_EFFECTS)})")
    ap.add_argument("--max-effects", type=int, default=3, help="单个变体最多叠加几种手法 (默认 3)")
    ap.add_argument("--strength", choices=list(STRENGTH_IDX), default="normal",
                    help="手法幅度: mild/normal/strong (默认 normal)")
    ap.add_argument("--crf", type=int, default=23, help="H.264 质量, 越小越清晰 (默认 23)")
    ap.add_argument("--preset", default="veryfast", help="x264 preset (默认 veryfast)")
    ap.add_argument("--recursive", action="store_true", help="递归扫描输入目录")
    ap.add_argument("--jobs", type=int, default=2, help="并行源视频数 (默认 2)")
    ap.add_argument("--dry-run", action="store_true", help="只打印命令, 不执行")
    ap.add_argument("--skip-existing", action="store_true",
                    help="断点续跑: 目标文件已存在且有效则跳过, 不重新生成")
    ap.add_argument("--name-mode", choices=["stem", "drama", "custom"], default="stem",
                    help="命名模式: stem=源文件名(默认) / drama=每条素材按自身剧名 / custom=统一用 --drama-name")
    ap.add_argument("--name-style", choices=["standard", "fprefix"], default="standard",
                    help="命名风格: standard=v2.18 默认段序 / fprefix=v2.19 "
                         "{类型}-{剧名}-{日期}裂变-syy-序号（不写手法段，也不保留源名 f-编号）")
    ap.add_argument("--drama-name", default=None, help="自定义剧名(用于 custom, 或覆盖 drama 模式的提取结果)")
    ap.add_argument("--drama-map", default=None,
                    help="按文件指定剧名的 JSON 映射文件, 形如 {\"源文件名\": \"剧名\"}; "
                         "优先级高于 --drama-name 和自动提取")
    ap.add_argument("--date-tag", default="", help="命名中的日期段, 如 261209")
    ap.add_argument("--variant-tag", default="视频裂变衍生-SYY", help="命名标识段: 按第一个 - 拆成 类型(放最前) + 缩写(放日期后)")
    ap.add_argument("--regions", default="国内,国外",
                    help="地区后缀(默认 国内,国外): 每个变体裂一次再复制成多份, 文件名末尾加 -国内/-国外; 传空字符串关闭")
    ap.add_argument("--no-effect-tag", action="store_true",
                    help="文件名不带手法标记（默认带, 例: 视频裂变衍生-锐化+缩放-剧名-261214-SYY-01.mp4）")
    ap.add_argument("--effect-sep", default="+",
                    help="手法标记之间的连接符（默认 +）")
    args = ap.parse_args()

    for exe in ("ffmpeg", "ffprobe"):
        if not shutil.which(exe):
            print(f"[错误] 找不到 {exe}, 请先安装并加入 PATH", file=sys.stderr)
            return 2

    effects = [e.strip() for e in args.effects.split(",") if e.strip()]
    bad = [e for e in effects if e not in VALID_EFFECTS]
    if bad:
        print(f"[错误] 未知手法: {bad}; 可选: {VALID_EFFECTS}", file=sys.stderr)
        return 2
    if not effects:
        print("[错误] 未启用任何手法", file=sys.stderr)
        return 2
    # 每条视频必须至少 2 种手法: 不足则自动补齐, max-effects 下限为 2
    if len(effects) < 2:
        for e in ALL_EFFECTS:
            if e not in effects:
                effects.append(e)
                break
        print(f"[提示] 手法不足 2 种, 已自动补为: {effects}")
    if args.max_effects < 2:
        args.max_effects = 2
        print("[提示] --max-effects 下限为 2, 已自动调整为 2")

    inputs = collect_inputs(args.inputs, args.recursive)
    if not inputs:
        print("[错误] 没有找到可用视频", file=sys.stderr)
        return 2

    rng = random.Random(args.seed)
    region_list = [x.strip() for x in (args.regions or "").split(",") if x.strip()]
    out_dir = Path(args.output_dir)
    all_records: dict[str, list[dict[str, Any]]] = {}
    # 命名按顺序预先分配, 保证同剧名素材编号连续且不重复(与并行无关)
    drama_map = load_drama_map(Path(args.drama_map) if args.drama_map else None)
    name_map = assign_names(inputs, args.name_mode, args.drama_name,
                            args.date_tag, args.variant_tag, args.count, drama_map,
                            name_style=args.name_style)

    # 整批手法分配表: 先枚举所有组合再打乱轮发, 保证同一批里不出现"全是同一套手法"。
    # 用户 2026-12-11: 不能全部用同样的手法, 必须多种组合并存, 每条至少 2 种。
    schedule = build_combo_schedule(random.Random(args.seed),
                                    effects, args.max_effects)
    total_variants = len(inputs) * args.count
    combo_map: dict[str, list[tuple[str, ...]]] = {}
    cursor = 0
    for src in inputs:
        combo_map[str(src)] = [schedule[(cursor + j) % len(schedule)]
                               for j in range(args.count)]
        cursor += args.count
    if total_variants > len(schedule):
        print(f"[提示] 本次 {total_variants} 条 > 可用组合 {len(schedule)} 种, "
              f"组合会从第 {len(schedule) + 1} 条起循环复用")
    else:
        print(f"[手法] {total_variants} 条分到 {total_variants} 种不同组合"
              f"（组合池共 {len(schedule)} 种，每条 2~{min(args.max_effects, len(effects))} 种手法）")

    if args.name_mode != "stem" or args.name_style == "fprefix":
        if args.name_style == "fprefix":
            print(f"[命名] fprefix 风格: 类型-剧名-日期裂变-syy-序号（不含 f-编号），例: "
                  f"{build_fprefix_stem('原片-剧名', args.date_tag or '261228', 1)}.mp4")
        else:
            print(f"[命名] 格式: 类型-手法-剧名-日期-缩写-序号，例: "
                  f"{build_stem('剧名', args.date_tag or '', args.variant_tag, '锐化' + args.effect_sep + '缩放', 1)}.mp4")
        for src in inputs:
            drama, offset = name_map[str(src)]
            print(f"[命名] {src.name} -> {drama}  {offset + 1:02d}..{offset + args.count:02d}")

    def task(src: Path, r: random.Random) -> list[dict[str, Any]]:
        drama, offset = name_map[str(src)]
        return fission_one(src, out_dir, args.count, r, effects, args.max_effects,
                           args.strength, args.crf, args.preset, args.dry_run, drama,
                           args.date_tag, args.variant_tag, offset,
                           args.skip_existing,
                           tag_effects=not args.no_effect_tag,
                           effect_sep=args.effect_sep,
                           combos=combo_map[str(src)],
                           regions=region_list,
                           name_style=args.name_style)

    if args.jobs <= 1 or len(inputs) == 1:
        for src in inputs:
            all_records[str(src)] = task(src, rng)
    else:
        # 每个源文件的种子必须各自不同: 之前统一用 args.seed, 并行跑整批时
        # 每条源片拿到的 RNG 状态完全一样, 结果 60 条全是同一个手法组合(实测 2026-12-11),
        # 等于整批手法雷同、失去去重意义。改成 seed+文件名 派生, 可复现且互不相同。
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {
                pool.submit(task, src, random.Random(
                    f"{args.seed}:{src.name}" if args.seed is not None else i)): src
                for i, src in enumerate(inputs)
            }
            for fut in as_completed(futures):
                src = futures[fut]
                try:
                    all_records[str(src)] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"[失败] {src.name}: {exc}", file=sys.stderr)

    if not args.dry_run:
        manifest = out_dir / "fission_manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        old: dict[str, Any] = {}
        if manifest.exists():
            try:
                old = json.loads(manifest.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                old = {}
        backfill_reused(old, all_records)
        old.update(all_records)
        manifest.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n完成: {sum(len(v) for v in all_records.values())} 个变体 -> {out_dir}")
        print(f"清单: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
