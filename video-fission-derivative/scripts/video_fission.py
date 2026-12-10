#!/usr/bin/env python3
"""
video_fission.py -- 视频随机裂变引擎

对每条源视频随机组合 6 种差异化手法，生成多个"指纹不同、观感正常"的副本。
6 种手法：画面锐化 / 缩放画面 / 视频加速 / 随机抽帧 / 掐头去尾 / 智能调色
（2026-12-10 起：动感扫光彻底移除，由智能调色顶替；调色按原片 ±10% 封顶）

依赖: ffmpeg + ffprobe (需在 PATH 中)

用法示例:
  python video_fission.py in.mp4 -o out/ -n 5
  python video_fission.py ./clips -o out/ -n 3 --seed 42 --recursive
  python video_fission.py in.mp4 -o out/ -n 2 --effects color,zoom,speed --dry-run
  python video_fission.py ./clips -o out/ -n 5 --drama-name "Gorda_y_Traicionada" --date-tag 261209 --variant-tag "视频裂变-SYY"

命名模板:
  默认 {stem}_fission_{i:02d}{ext}
  提供 --drama-name 时改用 {drama}[(n)]-{date}-{tag}-{i}{ext}，n 为同剧名下素材序号(仅重名时出现)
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

from naming import normalize_name

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}
ALL_EFFECTS = ["sharpen", "zoom", "speed", "frame_drop", "trim", "color"]
# 2026-12-10 用户定版: 动感扫光(sweep)彻底移除, 智能调色(color)转正为默认第 6 种手法
VALID_EFFECTS = list(ALL_EFFECTS)

EFFECT_CN = {
    "sharpen": "画面锐化",
    "zoom": "缩放画面",
    "speed": "视频加速",
    "frame_drop": "随机抽帧",
    "trim": "掐头去尾",
    "color": "智能调色",
}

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
        "-show_entries", "stream=index", "-of", "json", str(video),
    ], capture=True)
    has_audio = bool(json.loads(audio_cp.stdout or "{}").get("streams"))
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
            "luma": luma}


def pick(rng: random.Random, key: str, strength: str) -> float:
    lo, hi = RANGES[key][STRENGTH_IDX[strength]]
    return rng.uniform(lo, hi)


def make_plan(rng: random.Random, effects: list[str], max_effects: int, strength: str,
              info: dict[str, Any]) -> dict[str, Any]:
    """为单个变体生成手法子集 + 随机参数。每条至少 2 种手法(用户 2026-12-09 要求)。"""
    upper = min(max_effects, len(effects))
    lower = min(2, upper)  # 至少 2 种; 若用户只启用 1 种则按 1 种处理
    n_effects = rng.randint(lower, upper)
    chosen = rng.sample(effects, n_effects)
    plan: dict[str, Any] = {"effects": chosen, "params": {}}
    p = plan["params"]
    w, h, d = info["w"], info["h"], info["duration"]

    if "sharpen" in chosen:
        p["sharpen_luma"] = round(pick(rng, "sharpen_luma", strength), 2)
        p["sharpen_chroma"] = round(pick(rng, "sharpen_chroma", strength), 2)
    if "zoom" in chosen:
        z = pick(rng, "zoom", strength)
        sw = int(w * z) // 2 * 2
        sh = int(h * z) // 2 * 2
        sw, sh = max(sw, w + 2), max(sh, h + 2)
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
    return plan


def build_command(src: Path, dst: Path, plan: dict[str, Any], info: dict[str, Any],
                  crf: int, preset: str) -> list[str]:
    p = plan["params"]
    chosen = plan["effects"]

    vfs: list[str] = []
    if "trim" in chosen:
        vfs.append(f"trim=start={p['trim_start']}:end={p['trim_end']},setpts=PTS-STARTPTS")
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
        vfs.append(f"scale={p['zoom_scale']},crop={p['zoom_crop']}")
    if "color" in chosen:
        vfs.append(
            f"eq=brightness={p['brightness']}:contrast={p['contrast']}:"
            f"saturation={p['saturation']}:gamma={p['gamma']}"
        )
    if "sharpen" in chosen:
        vfs.append(f"unsharp=5:5:{p['sharpen_luma']}:5:5:{p['sharpen_chroma']}")

    cmd: list[str] = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]

    fc: list[str] = []
    vchain = ",".join(vfs)
    fc.append(f"[0:v]{vchain},format=yuv420p[vout]" if vchain else "[0:v]format=yuv420p[vout]")

    if info["has_audio"]:
        afs: list[str] = []
        if "trim" in chosen:
            afs.append(f"atrim=start={p['trim_start']}:end={p['trim_end']},asetpts=PTS-STARTPTS")
        # 加速 + 抽帧缩短的视频都要让音频同步提速, 否则音画错位
        combined = speed_ratio * drop_ratio
        if abs(combined - 1.0) > 1e-4:
            afs.append(f"atempo={combined:.4f}")
        achain = ",".join(afs)
        fc.append(f"[0:a]{achain}[aout]" if achain else "[0:a]anull[aout]")

    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]"]
    if info["has_audio"]:
        cmd += ["-map", "[aout]"]
    else:
        cmd += ["-an"]
    cmd += [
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


def is_valid_video(p: Path) -> bool:
    """文件存在且 ffprobe 能读出时长, 才算有效成品(用于断点续跑跳过)。"""
    if not p.exists() or p.stat().st_size == 0:
        return False
    try:
        cp = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                  "-of", "csv=p=0", str(p)], capture=True, check=False)
        return cp.returncode == 0 and bool((cp.stdout or "").strip())
    except Exception:  # noqa: BLE001
        return False


def fission_one(src: Path, dst_dir: Path, count: int, rng: random.Random,
                effects: list[str], max_effects: int, strength: str,
                crf: int, preset: str, dry_run: bool, name: str,
                offset: int = 0, skip_existing: bool = False) -> list[dict[str, Any]]:
    info = probe(src)
    records: list[dict[str, Any]] = []
    dst_dir.mkdir(parents=True, exist_ok=True)
    for i in range(1, count + 1):
        plan = make_plan(rng, effects, max_effects, strength, info)
        dst = dst_dir / f"{name}-{offset + i:02d}{src.suffix.lower()}"
        # 断点续跑: 已存在且有效则跳过, 不重新生成(清单里标记为复用)
        if skip_existing and not dry_run and is_valid_video(dst):
            records.append({"output": str(dst), "status": "reused"})
            print(f"[跳过] {dst.name} 已存在")
            continue
        cmd = build_command(src, dst, plan, info, crf, preset)
        if dry_run:
            print(" ".join(cmd))
        else:
            cp = run(cmd, capture=True, check=False)
            if cp.returncode != 0:
                print(f"[失败] {dst.name}: {cp.stderr.strip()[-500:]}", file=sys.stderr)
                continue
        records.append({
            "output": str(dst),
            "effects": [EFFECT_CN[e] for e in plan["effects"]],
            "params": plan["params"],
        })
        print(f"[OK] {dst.name}  <-  {', '.join(EFFECT_CN[e] for e in plan['effects'])}")
    return records


def extract_drama(filename: str) -> str:
    """从素材文件名提取剧名。

    命名习惯: 上传人-语种-剧名-国外-... 或 上传人-英语-剧名-...  (取第 3 段)
    个别带日期: 上传人-US-剧名-261127-...                (仍取第 3 段)
    文件名含剧名本身带的连字符(如 On My Divorce Night, the Mafia Don
    Recognized Me 无连字符)时可正确处理; 若第 3 段是语种Repeat则回退。
    小剧场 (1).mp4 这类无分段名返回 '小剧场'。

    返回前统一过 normalize_name: 剧名里的下划线还原为空格。
    """
    stem = Path(filename).stem
    parts = [p.strip() for p in stem.split("-") if p.strip()]
    if len(parts) >= 3:
        drama = parts[2]
        # 第 3 段若是日期/语种等元数据, 继续往后找第一个像剧名的段
        if drama.isdigit() or drama in {"US", "英语", "国外", "国内"}:
            for p in parts[3:]:
                if not p.isdigit() and p not in {"US", "英语", "国外", "国内"}:
                    drama = p
                    break
        return normalize_name(drama)
    if stem.lower().startswith("小剧场"):
        return "小剧场"
    return normalize_name(stem)


def assign_names(inputs: list[Path], name_mode: str, drama_name: str | None,
                 date_tag: str, variant_tag: str, count: int) -> dict[str, tuple[str, int]]:
    """为每个源文件生成 (输出基名, 起始编号偏移)。

    返回 {源文件绝对路径: (基名, offset)}。offset 让同一剧名的多条素材
    裂变编号连续累加: 第 1 条素材 -01..-05, 第 2 条 -06..-10, 依此类推。
    """
    names: dict[str, tuple[str, int]] = {}
    drama_offsets: dict[str, int] = {}

    if name_mode == "drama":
        for src in inputs:
            drama = (normalize_name(drama_name) if drama_name is not None
                     else extract_drama(src.name))
            base = f"{drama}-{date_tag}-{variant_tag}"
            offset = drama_offsets.get(drama, 0)
            names[str(src)] = (base, offset)
            drama_offsets[drama] = offset + count
        return names

    if name_mode == "custom":
        # 单一剧名给所有素材(用户显式指定 --drama-name 且未用 per-file)
        drama = normalize_name(drama_name) if drama_name else "未命名"
        for i, src in enumerate(inputs):
            names[str(src)] = (f"{drama}-{date_tag}-{variant_tag}", i * count)
        return names

    # 默认模式: 用源文件名做基名, 各自从 1 开始
    for src in inputs:
        names[str(src)] = (normalize_name(src.stem), 0)
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description="视频裂变: 6 种手法随机组合生成差异化副本")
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
    ap.add_argument("--drama-name", default=None, help="自定义剧名(用于 custom, 或覆盖 drama 模式的提取结果)")
    ap.add_argument("--date-tag", default="", help="命名中的日期段, 如 261209")
    ap.add_argument("--variant-tag", default="视频裂变衍生-SYY", help="命名中的衍生标识段")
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
    out_dir = Path(args.output_dir)
    all_records: dict[str, list[dict[str, Any]]] = {}
    # 命名按顺序预先分配, 保证同剧名素材编号连续且不重复(与并行无关)
    name_map = assign_names(inputs, args.name_mode, args.drama_name,
                            args.date_tag, args.variant_tag, args.count)
    if args.name_mode != "stem":
        for src in inputs:
            base, offset = name_map[str(src)]
            print(f"[命名] {src.name} -> {base}-{offset + 1:02d}..{offset + args.count:02d}")

    def task(src: Path, r: random.Random) -> list[dict[str, Any]]:
        base, offset = name_map[str(src)]
        return fission_one(src, out_dir, args.count, r, effects, args.max_effects,
                           args.strength, args.crf, args.preset, args.dry_run, base, offset,
                           args.skip_existing)

    if args.jobs <= 1 or len(inputs) == 1:
        for src in inputs:
            all_records[str(src)] = task(src, rng)
    else:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {
                pool.submit(task, src, random.Random(args.seed if args.seed is not None else i)): src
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
        old.update(all_records)
        manifest.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n完成: {sum(len(v) for v in all_records.values())} 个变体 -> {out_dir}")
        print(f"清单: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
