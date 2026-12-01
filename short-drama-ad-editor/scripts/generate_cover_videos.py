#!/usr/bin/env python3
"""
AI 图生视频封面素材协调器 (v1.2，配套 pipeline v2.5)。

spec 只生成 201..210 的规格，不代表视频已完成，也不调用生成 API 或 TTS。
apply-cta 仅处理用户提供的十条视频与已核实同语种口播，全部预检后才渲染。
既有成片必须通过输入/CTA/口播哈希、技术检查与完整解码才能复用。
"""

import hashlib
import json
import math
import sys
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from datetime import datetime

from cta_localization import build_cta_config, validate_voiceover, cta_video_filter

VERSION = "1.2"


# ── 10 组封面风格定义 (通用化模板, {drama_keywords} 为占位符) ────────────
# 每组包含：ImageGen prompt（英文） + video-fx 模板
# generate_spec() 中通过 drama_name + keywords 填充占位符

COVER_STYLES = [
    {
        "id": 1,
        "style_name": "电影海报风 (Cinematic Poster)",
        "image_prompt_template": (
            "Vertical movie poster style, 720x1280, dramatic lighting, "
            "cinematic composition. {drama_keywords}. Dark atmosphere, "
            "high contrast chiaroscuro, film grain texture. Text-free."
        ),
        "fx_template": "zoomin",
        "fx_prompt": "Slow dramatic zoom in on the poster, cinematic motion",
    },
    {
        "id": 2,
        "style_name": "暗黑悬疑风 (Dark Suspense)",
        "image_prompt_template": (
            "Dark suspense thriller style, 720x1280, noir aesthetic. "
            "{drama_keywords}. Faint glowing light source, mysterious shadows. "
            "Cold blue and deep black color palette. No text."
        ),
        "fx_template": "windonface",
        "fx_prompt": "Gentle wind effect, mysterious atmosphere",
    },
    {
        "id": 3,
        "style_name": "浪漫唯美风 (Romantic Ethereal)",
        "image_prompt_template": (
            "Soft romantic aesthetic, 720x1280, dreamy bokeh background. "
            "{drama_keywords}. Warm golden hour light, "
            "pastel tones, lens flare. No text."
        ),
        "fx_template": "fuzzy",
        "fx_prompt": "Soft dreamy blur effect, romantic atmosphere, ethereal glow",
    },
    {
        "id": 4,
        "style_name": "宫廷奢华风 (Royal Opulence)",
        "image_prompt_template": (
            "Royal palace luxury style, 720x1280, ornate golden details. "
            "{drama_keywords}. Rich jewel tones, "
            "Baroque ornamentation, dramatic composition. No text."
        ),
        "fx_template": "picmotion",
        "fx_prompt": "Subtle portrait motion, regal presence",
    },
    {
        "id": 5,
        "style_name": "现代都市风 (Modern Urban)",
        "image_prompt_template": (
            "Modern city style, 720x1280, sleek urban backdrop. "
            "{drama_keywords}. Tension in the atmosphere. Cool blue tones, "
            "clean lines, contemporary architecture. No text."
        ),
        "fx_template": "zoomout",
        "fx_prompt": "Slow zoom out revealing more of the urban scene",
    },
    {
        "id": 6,
        "style_name": "手绘插画风 (Hand-Drawn Illustration)",
        "image_prompt_template": (
            "Beautiful hand-drawn illustration, 720x1280, watercolor and ink style. "
            "{drama_keywords}. Painted in warm "
            "watercolors with ink linework. Storybook illustration aesthetic. "
            "Soft edges, artistic brush strokes. No text."
        ),
        "fx_template": "animelive",
        "fx_prompt": "Anime-style live effect, subtle animation of the illustration",
    },
    {
        "id": 7,
        "style_name": "科幻炫光风 (Cyberpunk Neon)",
        "image_prompt_template": (
            "Cyberpunk aesthetic, 720x1280, neon lights and holographic elements. "
            "{drama_keywords}. Purple and cyan color palette, "
            "rain-slicked surfaces, high-tech atmosphere. No text."
        ),
        "fx_template": "cyber",
        "fx_prompt": "Cyberpunk transformation effect, neon glow animation",
    },
    {
        "id": 8,
        "style_name": "复古胶片风 (Vintage Film)",
        "image_prompt_template": (
            "Vintage film photography style, 720x1280, grainy analog aesthetic. "
            "{drama_keywords}. Shot on vintage Kodak film. Warm sepia tones, light leaks, "
            "film grain, nostalgic mood. No text."
        ),
        "fx_template": "livephoto",
        "fx_prompt": "Live photo effect, subtle motion like a memory coming alive",
    },
    {
        "id": 9,
        "style_name": "极简剪影风 (Minimalist Silhouette)",
        "image_prompt_template": (
            "Minimalist silhouette art, 720x1280, stark high contrast. "
            "{drama_keywords}. Split lighting, half warm half cold. "
            "Clean geometric composition, dramatic negative space. No text."
        ),
        "fx_template": "cartoonlive",
        "fx_prompt": "Cartoon live effect, subtle animation bringing silhouettes to life",
    },
    {
        "id": 10,
        "style_name": "漫画分镜风 (Comic Panel)",
        "image_prompt_template": (
            "Manga comic panel style, 720x1280, dynamic composition. "
            "Multiple overlapping panels showing: {drama_keywords}. "
            "Dramatic screentone shading, speed lines, Japanese manga aesthetic. No text."
        ),
        "fx_template": "onestory",
        "fx_prompt": "Continuous story effect, panels flowing into each other",
    },
]


def generate_spec(drama_name: str, output_dir: str, keywords: str = None,
                  language: str = None, project_id: str = None) -> dict:
    """仅生成规格；已有目录使用默认文件名，否则精确保留传入路径。"""
    drama_keywords = keywords or f"Key dramatic scene from {drama_name}"
    cta = build_cta_config(drama_name, explicit=language)

    spec = {
        "version": VERSION,
        "status": "spec_ready",
        "cta": cta,
        "cta_language": cta["language"],
        "voiceover_language": None,
        "drama_name": drama_name,
        "project_id": project_id,
        "drama_keywords": drama_keywords,
        "generated_at": datetime.now().isoformat(),
        "total_count": len(COVER_STYLES),
        "output_size": "720x1280",
        "fps": 30,
        "duration_seconds": 10,
        "cover_videos": []
    }

    for style in COVER_STYLES:
        # 填充占位符
        prompt = style["image_prompt_template"].format(drama_keywords=drama_keywords)
        spec["cover_videos"].append({
            "id": style["id"],
            "global_index": 200 + style["id"],  # 序号 201-210
            "style_name": style["style_name"],
            "image_prompt": prompt,
            "fx_template": style["fx_template"],
            "fx_prompt": style["fx_prompt"],
            "image_output": None,   # 由 ImageGen 返回
            "video_output": None,   # 由 video-fx 返回
            "final_output": None,   # 叠加 CTA 后的最终文件
            "cta_decision": None,   # smart_cta_placement 检测结果
        })

    spec_path = Path(output_dir)
    if spec_path.is_dir():
        spec_path = spec_path / "cover_video_spec.json"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    with open(spec_path, "x", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)

    print(f"已生成10组封面规格（尚无视频完成）: {spec_path}")
    print(f"   共 {len(COVER_STYLES)} 组 (ImageGen prompt + video-fx template)")
    return spec


def _save_spec(path, spec):
    with Path(path).open("w", encoding="utf-8") as handle:
        json.dump(spec, handle, ensure_ascii=False, indent=2)


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _probe_media(path):
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"媒体探测失败: {path}: {result.stderr[-500:]}")
    info = json.loads(result.stdout)
    if not info.get("streams"):
        raise ValueError(f"媒体没有可用轨道: {path}")
    return info


def _duration(info, stream=None):
    value = (stream or {}).get("duration")
    if value in (None, "N/A"):
        value = info.get("format", {}).get("duration")
    duration = float(value)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("媒体时长必须是有限正数")
    return duration


def _validate_output(path):
    """尺寸、帧率、时长、音轨和完整解码全部通过才返回审计结果。"""
    info = _probe_media(path)
    video = [s for s in info["streams"] if s.get("codec_type") == "video"]
    audio = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    if len(video) != 1 or len(audio) != 1:
        raise ValueError(f"成片必须恰有一条视频和一条音轨: {path}")
    v = video[0]
    if (v.get("width"), v.get("height")) != (720, 1280):
        raise ValueError(f"成片尺寸不是720x1280: {path}")
    for field in ("avg_frame_rate", "r_frame_rate"):
        if Fraction(v.get(field, "0/1")) != 30:
            raise ValueError(f"成片帧率不是30fps: {path}")
    if v.get("pix_fmt") != "yuv420p" or v.get("sample_aspect_ratio") != "1:1":
        raise ValueError(f"成片像素格式或像素宽高比错误: {path}")
    for stream in (v, audio[0]):
        if stream.get("duration") in (None, "N/A"):
            raise ValueError(f"成片缺少轨道时长，无法完成全检: {path}")
    durations = [_duration(info), _duration(info, v), _duration(info, audio[0])]
    if any(abs(d - 10) > 0.06 for d in durations):
        raise ValueError(f"成片视频/音频/容器时长不是10秒: {path}: {durations}")
    for stream in (v, audio[0]):
        start_time = float(stream.get("start_time", 0))
        if not math.isfinite(start_time) or abs(start_time) > 0.06:
            raise ValueError(f"成片轨道起点异常: {path}")
    if v.get("nb_frames") not in (None, "N/A", "300", 300):
        raise ValueError(f"成片帧数不是300: {path}")
    result = subprocess.run([
        "ffmpeg", "-v", "error", "-xerror", "-err_detect", "explode",
        "-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-",
    ], capture_output=True, text=True)
    if result.returncode or result.stderr.strip():
        raise ValueError(f"成片完整解码失败: {path}: {result.stderr[-500:]}")
    return {"width": 720, "height": 1280, "fps": 30,
            "duration_seconds": durations[0], "audio_streams": 1, "decoded": True}


def _detect_cta(video_path):
    from smart_cta_placement import analyze_frame, extract_keyframe
    with tempfile.TemporaryDirectory(prefix="cover_cta_") as directory:
        frame = extract_keyframe(str(video_path), str(Path(directory) / "frame.png"))
        return analyze_frame(frame)["decision"]


def _safe_decision(video_path, failure_policy):
    try:
        decision = dict(_detect_cta(video_path))
        if decision.get("placement") not in ("top", "bottom", "skip_text"):
            raise ValueError("CTA检测未给出合法放置决策")
        if decision["placement"] == "skip_text":
            decision["cta_y_px"] = None
        else:
            y = float(decision["cta_y_px"])
            if not math.isfinite(y):
                raise ValueError("CTA坐标无效")
            # 共享排版器以300..800为中心，保证多行文字整体落在200..900内。
            decision["cta_y_px"] = max(300, min(800, int(y)))
            if decision["cta_y_px"] != y:
                decision["reason"] = f"{decision.get('reason', '')}；安全区坐标归一至{decision['cta_y_px']}"
        return decision
    except Exception as exc:
        if failure_policy == "skip_text":
            return {"placement": "skip_text", "cta_y_px": None,
                    "reason": f"CTA检测失败，明确跳过文字并保留口播: {exc}"}
        raise ValueError(f"CTA检测失败，阻断渲染: {video_path}: {exc}") from exc


def apply_cta_to_video(spec_path: str, voiceover_path: str,
                       output_dir: str, date_str: str, abbr: str = "SYY",
                       voiceover_language: str = None,
                       cta_detection_failure: str = "block") -> list:
    """全部十条预检后渲染；异常保存blocked状态并抛出，不覆盖既有成片。"""
    spec_path = Path(spec_path).resolve()
    with spec_path.open(encoding="utf-8") as handle:
        spec = json.load(handle)
    results = []
    covers = spec.get("cover_videos", [])
    for cover in covers:
        cover["final_output"] = None
        cover["status"] = "pending"
    try:
        if not spec.get("project_id"):
            raise ValueError("封面规格缺少本剧身份，禁止跨剧复用")
        if spec_path.name != "cover_video_spec.json" or spec_path.parent.name != "edit":
            raise ValueError("封面规格必须位于本剧edit目录")
        source_root = spec_path.parent.parent.resolve()
        identity = hashlib.sha256(str(source_root).casefold().encode("utf-8")).hexdigest()
        if spec.get("project_id") != identity or spec.get("drama_name") != source_root.name:
            raise ValueError("封面身份与所属素材文件夹不一致")
        if Path(output_dir).resolve() != (spec_path.parent / "cover_output").resolve():
            raise ValueError("封面成片必须写入本剧edit/cover_output")
        if cta_detection_failure not in ("block", "skip_text"):
            raise ValueError("CTA检测失败策略必须是block或skip_text")
        if spec.get("version") != VERSION or not isinstance(spec.get("cta"), dict):
            raise ValueError("缺少v1.2本地化CTA规格，请明确迁移规格后重试")
        if len(covers) != 10 or sorted(c["global_index"] for c in covers) != list(range(201, 211)):
            raise ValueError("必须完整提供201..210十个唯一封面槽位")
        cta = dict(spec["cta"])
        # 必须使用spec文案，不根据当前剧名或默认语言重新生成CTA。
        if not cta.get("lines") or not cta.get("text") or float(cta.get("start_seconds", -1)) != 0.5:
            raise ValueError("CTA文案缺失或未按0.5秒同步进入")
        missing = [c["global_index"] for c in covers
                   if not c.get("video_output") or not Path(c["video_output"]).is_file()]
        if any(c.get("video_output") and source_root not in Path(c["video_output"]).resolve().parents
               for c in covers):
            raise ValueError("封面视频素材不属于本剧目录")
        if not voiceover_path or not voiceover_language:
            raise ValueError("同语种CTA口播及语种声明尚未就绪；blocked，等待用户素材，不自动TTS")
        if missing:
            raise ValueError(f"全部渲染前阻断，video_output缺失或不是文件: {missing}")
        validate_voiceover(cta, voiceover_path, voiceover_language)
        cta["voice_status"] = "validated"
        spec["cta_language"] = cta["language"]
        spec["voiceover_language"] = cta["language"]
        voice_info = _probe_media(voiceover_path)
        voices = [s for s in voice_info["streams"] if s.get("codec_type") == "audio"]
        if len(voices) != 1:
            raise ValueError("口播必须提供唯一可用音轨")
        voice_duration = max(_duration(voice_info), _duration(voice_info, voices[0]))
        if voice_duration + 0.5 > 10:
            raise ValueError(f"口播{voice_duration:.3f}秒+0.5秒超过10秒，禁止截尾")
        voice_hash = _sha256(voiceover_path)
        output_dir = Path(output_dir).resolve()
        drama_name = spec["drama_name"]
        for token in (drama_name, date_str, abbr):
            if not token or any(char in str(token) for char in '/\\:*?"<>|') or str(token) in (".", ".."):
                raise ValueError("剧名、日期、缩写必须是合法文件名片段")
        inputs = {Path(c["video_output"]).resolve() for c in covers}
        inputs.add(Path(voiceover_path).resolve())
        plans = []
        # 本循环包括所有已有输出审计和命令构建；结束前不得开始成片渲染。
        for cover in covers:
            source = Path(cover["video_output"]).resolve()
            out_path = output_dir / f"{drama_name}-{date_str}-10秒封面素材-{abbr}-{cover['global_index']}.mp4"
            if out_path in inputs or out_path == spec_path:
                raise ValueError(f"输出与输入路径冲突: {out_path}")
            info = _probe_media(source)
            video = [s for s in info["streams"] if s.get("codec_type") == "video"]
            if len(video) != 1 or _duration(info, video[0]) < 10 - 1 / 30:
                raise ValueError(f"源视频必须含唯一视频轨且至少约10秒: {source}")
            has_audio = any(s.get("codec_type") == "audio" for s in info["streams"])
            decision = _safe_decision(source, cta_detection_failure)
            command = _build_ffmpeg_cta(
                source, voiceover_path, out_path,
                add_text=decision["placement"] != "skip_text", cta_y=decision["cta_y_px"],
                cta=cta, has_source_audio=has_audio, voiceover_duration=voice_duration,
            )
            input_hash = _sha256(source)
            payload = {"version": VERSION, "input_sha256": input_hash,
                       "voiceover_sha256": voice_hash, "cta": cta,
                       "voiceover_language": cta["language"],
                       "command": command, "cta_detection_failure": cta_detection_failure}
            cache_key = hashlib.sha256(json.dumps(
                payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            audit = None
            final_hash = None
            if out_path.exists():
                if not out_path.is_file() or cover.get("cache_key") != cache_key:
                    raise ValueError(f"已有输出缓存不匹配，禁止自动覆盖: {out_path}")
                final_hash = _sha256(out_path)
                if final_hash != cover.get("final_sha256"):
                    raise ValueError(f"已有输出哈希不匹配，疑似损坏或被修改: {out_path}")
                audit = _validate_output(out_path)
            elif cover.get("cache_key") or cover.get("final_sha256"):
                raise ValueError(f"已记录成片缺失或输出目录发生变化，请人工确认: {out_path}")
            plans.append((cover, out_path, decision, command, cache_key,
                          input_hash, audit, final_hash))
        output_dir.mkdir(parents=True, exist_ok=True)
        spec["status"] = "rendering"
        spec["cta"]["voice_status"] = "validated"
        spec.pop("error", None)
        _save_spec(spec_path, spec)
        for cover, out_path, decision, command, cache_key, input_hash, audit, final_hash in plans:
            if audit is None:
                result = subprocess.run(command, capture_output=True, text=True)
                if result.returncode:
                    raise ValueError(f"封面{cover['global_index']}渲染失败: {result.stderr[-500:]}")
                audit = _validate_output(out_path)
                final_hash = _sha256(out_path)
            cover.update({
                "cta_decision": decision, "cache_key": cache_key,
                "input_sha256": input_hash, "voiceover_sha256": voice_hash,
                "final_sha256": final_hash, "validation": audit,
                "cta_language": cta["language"], "voiceover_language": cta["language"],
                "final_output": str(out_path), "status": "complete",
            })
            results.append(str(out_path))
            _save_spec(spec_path, spec)
            print(f"[{cover['global_index']}] 已通过技术检查与完整解码: {out_path.name}")
        if len(results) != 10:
            raise ValueError(f"成片数量不完整: {len(results)}/10")
        spec["status"] = "complete"
        spec["completed_count"] = len(results)
        _save_spec(spec_path, spec)
        return results
    except Exception as exc:
        spec["status"] = "blocked"
        spec["completed_count"] = len(results)
        spec["error"] = str(exc)
        _save_spec(spec_path, spec)
        raise



def _build_ffmpeg_cta(video_path, voiceover_path, output_path,
                      add_text=True, cta_y=700, *, cta,
                      has_source_audio, voiceover_duration):
    """纯命令构建：不探测、不渲染；测试可mock共享字体/滤镜函数。"""
    start = float(cta["start_seconds"])
    duration = float(voiceover_duration)
    if start != 0.5:
        raise ValueError("CTA文字与口播必须从0.5秒同步进入")
    if not math.isfinite(duration) or duration <= 0 or duration + start > 10:
        raise ValueError("口播时长+0.5秒必须<=10秒，禁止截尾")
    if add_text and (cta_y is None or not 200 <= float(cta_y) <= 900):
        raise ValueError("CTA坐标必须在200..900范围内")
    vf = cta_video_filter(cta, cta_y=cta_y, add_text=add_text)
    if not vf or vf.startswith(",") or ",," in vf:
        raise ValueError("共享CTA滤镜无效")
    graph = [f"[0:v:0]setpts=PTS-STARTPTS,{vf},trim=duration=10[v]"]
    audio_format = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    graph.append(
        f"[1:a:0]asetpts=PTS-STARTPTS,{audio_format},"
        f"afade=t=in:st=0:d=0.03,afade=t=out:st={max(0, duration - 0.03):.6f}:d=0.03,"
        "adelay=500:all=1,apad=whole_dur=10,atrim=duration=10[voice]"
    )
    if has_source_audio:
        graph.append(
            f"[0:a:0]asetpts=PTS-STARTPTS,{audio_format},volume=0.25,"
            "apad=whole_dur=10,atrim=duration=10[original]"
        )
        graph.append(
            "[original][voice]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,"
            "afade=t=in:st=0:d=0.03,afade=t=out:st=9.97:d=0.03[a]"
        )
    else:
        graph.append("[voice]afade=t=in:st=0:d=0.03,afade=t=out:st=9.97:d=0.03[a]")
    return [
        "ffmpeg", "-n", "-i", str(video_path), "-i", str(voiceover_path),
        "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-r", "30", "-t", "10", "-movflags", "+faststart", str(output_path),
    ]


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="封面视频协调器 v1.2（规格不等于成片）")
    subparsers = parser.add_subparsers(dest="command", required=True)
    spec_parser = subparsers.add_parser("spec", help="仅生成十组封面规格，不调用生成API")
    spec_parser.add_argument("--drama", required=True, help="剧名或含语种标注的素材文件夹名")
    spec_parser.add_argument("--keywords", help="剧情关键元素")
    spec_parser.add_argument("--language", help="目标CTA语种；未指定时按剧名标注识别")
    spec_parser.add_argument("--project-id", help="所属剧目的目录身份指纹；编排器调用必须提供")
    spec_parser.add_argument("--output", default="cover_video_spec.json", help="精确输出JSON文件路径，不覆盖")
    apply_parser = subparsers.add_parser("apply-cta", help="全量预检后叠加本地化CTA及同语种口播")
    apply_parser.add_argument("--spec", required=True, help="v1.2规格JSON路径")
    apply_parser.add_argument("--voiceover", help="用户提供的已审核口播路径；缺失时明确阻断")
    apply_parser.add_argument("--voiceover-language", help="必须声明与spec CTA一致的口播语种")
    apply_parser.add_argument("--output-dir", required=True, help="最终输出目录")
    apply_parser.add_argument("--date", required=True, help="日期 YYYY.MM.DD")
    apply_parser.add_argument("--abbr", default="SYY", help="人名缩写")
    apply_parser.add_argument("--cta-detection-failure", choices=("block", "skip_text"), default="block",
                              help="检测失败默认阻断；skip_text明确仅保留口播")
    args = parser.parse_args(argv)
    try:
        if args.command == "spec":
            if Path(args.output).is_dir():
                raise ValueError("--output必须是精确JSON文件名，不能是目录")
            generate_spec(args.drama, args.output, args.keywords, args.language, args.project_id)
            return 0
        outputs = apply_cta_to_video(
            args.spec, args.voiceover, args.output_dir, args.date, args.abbr,
            args.voiceover_language, args.cta_detection_failure,
        )
        return 0 if len(outputs) == 10 else 1
    except Exception as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())