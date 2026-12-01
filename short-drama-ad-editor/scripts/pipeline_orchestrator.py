#!/usr/bin/env python3
"""短剧广告五轨并发编排器 v2.5。

高光渲染不是轨道D完成；封面规格不是轨道C完成。
finalize（别名 assemble）仅在200条高光和10条真实封面通过全量门禁后交付。
"""

import argparse
import copy
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
STATE_FILE_NAME = "pipeline_state.json"
TRACK_PENDING = "pending"
TRACK_RUNNING = "running"
TRACK_DONE = "done"
TRACK_FAILED = "failed"
TRACK_BLOCKED = "blocked"
TRACK_SKIPPED = "skipped"
TRACKS = {
    "A_analysis": "素材分析与排名", "B_masters": "片尾母版预生成",
    "C_covers": "AI封面视频", "D_render": "渲染与拼接", "E_deliver": "审计与交付",
}
STYLE_NAMES = {"dynamic": "动态片尾类型", "pause": "暂停键类型", "spinner": "旋转加载圈类型"}
NAME_PATTERN = re.compile(r"^(.+)-(\d{4}\.\d{2}\.\d{2})-(动态片尾类型|暂停键类型|旋转加载圈类型|10秒封面素材)-(.+)-(\d{3})\.mp4$")


def ffmpeg():
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe():
    return shutil.which("ffprobe") or "ffprobe"


def run_quiet(cmd, timeout=600):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def probe_video(path):
    """探测视频规格及音轨，不以容器可读代替完整解码。"""
    try:
        rc, out, _ = run_quiet([
            ffprobe(), "-v", "error", "-of", "json", "-show_streams", "-show_format", str(path),
        ])
        if rc:
            return None
        data = json.loads(out)
        streams = data.get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not v:
            return None
        rate = v.get("avg_frame_rate") or v.get("r_frame_rate", "0/1")
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0
        duration = float(data.get("format", {}).get("duration", v.get("duration", 0)))
        if not math.isfinite(fps) or not math.isfinite(duration):
            return None
        return {"width": int(v["width"]), "height": int(v["height"]), "fps": fps,
                "duration": duration, "codec": v.get("codec_name", "unknown"),
                "has_audio": any(s.get("codec_type") == "audio" for s in streams)}
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        return None


def probe_audio_duration(path):
    rc, out, err = run_quiet([
        ffprobe(), "-v", "error", "-of", "json", "-show_streams", "-show_format", str(path),
    ])
    if rc:
        raise ValueError(f"口播无法探测: {err[-200:]}")
    data = json.loads(out)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not audio:
        raise ValueError("口播文件没有音轨")
    duration = float(audio.get("duration") or data.get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("口播时长无效")
    return duration


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def count_mp4s(directory):
    return len(list(Path(directory).glob("*.mp4"))) if Path(directory).is_dir() else 0


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _inside(path, parent):
    path, parent = Path(path).resolve(), Path(parent).resolve()
    return path == parent or parent in path.parents


def project_identity(source):
    return hashlib.sha256(str(Path(source).resolve()).casefold().encode("utf-8")).hexdigest()


def validate_project_binding(state, edit_dir=None, verify_sources=True):
    """Fail closed before any parallel job: source, state, manifest and export belong to one drama."""
    project = state["project"]
    source = Path(project["source_dir"]).resolve()
    edit = Path(project["edit_dir"]).resolve()
    output = Path(project["output_dir"]).resolve()
    export = Path(project["export_dir"]).resolve()
    if not source.is_dir() or project["drama_name"] != source.name:
        raise ValueError("剧目身份与素材文件夹不一致")
    if edit != source / "edit" or (edit_dir is not None and edit != Path(edit_dir).resolve()):
        raise ValueError("状态目录不是本剧素材文件夹的edit")
    if export != output / f"{source.name}-导出" or _inside(export, source) or _inside(source, export):
        raise ValueError("导出目录未与本剧唯一对应或与源目录重叠")
    if _inside(output, source) or _inside(source, output):
        raise ValueError("输出父目录与源目录重叠")
    if project.get("project_id") != project_identity(source):
        raise ValueError("项目身份指纹缺失或与素材目录不符；旧状态须单独迁移，禁止自动复用")
    sources = state.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("源素材清单为空")
    current = {p.name: p for p in source.iterdir() if p.is_file() and
               p.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}}
    if set(current) != {r.get("name") for r in sources} or len(current) != len(sources):
        raise ValueError("源素材集合与初始化清单不同，禁止继续")
    for record in sources:
        path = Path(record["path"]).resolve()
        if path != current[record["name"]].resolve() or path.parent != source:
            raise ValueError("源素材路径串剧或不在本剧顶层")
        if not record.get("sha256"):
            raise ValueError("缺少源素材SHA256，不能以同名文件替代来源校验")
        if verify_sources and sha256_file(path) != record["sha256"]:
            raise ValueError(f"源素材内容变化: {path}")
    cover_sources = state.get("cover_sources", [])
    if not isinstance(cover_sources, list):
        raise ValueError("封面图片清单不是有效列表")
    current_images = {p.name: p for p in source.iterdir() if p.is_file() and
                      p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}}
    if set(current_images) != {r.get("name") for r in cover_sources} or len(current_images) != len(cover_sources):
        raise ValueError("封面图片集合与本剧初始化清单不一致")
    for record in cover_sources:
        path = Path(record["path"]).resolve()
        if path != current_images[record["name"]].resolve() or path.parent != source:
            raise ValueError("封面图片路径串剧")
        if verify_sources and sha256_file(path) != record.get("sha256"):
            raise ValueError("封面图片内容变化")
    return project["project_id"]


def validate_batch_bindings(states):
    """Validate ALL independent drama mappings before submitting ANY worker."""
    sources, edits, exports, ids = set(), set(), set(), set()
    for state in states:
        identity = validate_project_binding(state)
        p = state["project"]
        source, edit, export = (str(Path(p[key]).resolve()).casefold()
                                for key in ("source_dir", "edit_dir", "export_dir"))
        if source in sources or edit in edits or export in exports or identity in ids:
            raise ValueError("多剧出现重复源/状态/导出目录，禁止并行")
        if any(_inside(source, other) or _inside(other, source) or
               _inside(export, other) or _inside(other, export)
               for other in (*sources, *exports)):
            raise ValueError("多剧源/导出目录存在嵌套交叉，禁止并行")
        sources.add(source)
        edits.add(edit)
        exports.add(export)
        ids.add(identity)
    if len(states) < 1:
        raise ValueError("没有可调度剧目")
    return len(states)


def artifact_path(state, value):
    if isinstance(value, dict):
        value = value.get("path") or value.get("output") or value.get("final_output")
    if not value:
        raise ValueError("产物路径缺失")
    path = Path(value)
    return path if path.is_absolute() else Path(state["project"]["edit_dir"]) / path


def require_in_edit(state, path):
    path = Path(path).resolve()
    try:
        path.relative_to(Path(state["project"]["edit_dir"]).resolve())
    except ValueError:
        raise ValueError(f"交付输入必须位于edit内: {path}")
    return path


def ensure_cta(state):
    """旧状态仅在内存升级，识别失败明确阻断，绝不默认英语。"""
    try:
        from cta_localization import build_cta_config, resolve_language
        project = state["project"]
        detected = resolve_language(project["source_dir"], explicit=project.get("language"))
        if (not detected.get("code") or detected["code"] in ("unknown", "conflict", "und")
                or detected.get("source") in ("unknown", "fallback")):
            raise ValueError("素材语言未知或冲突；无标注才允许明确默认英语")
        cta = state.get("cta")
        if not cta:
            cta = build_cta_config(project["source_dir"], explicit=project.get("language"))
            state["cta"] = cta
        if not cta.get("language") or not cta.get("locale") or not cta.get("text"):
            raise ValueError("CTA语言配置不完整")
        if cta["language"] != detected["code"] or cta["locale"] != detected["locale"]:
            raise ValueError("已存CTA语言与素材识别冲突")
        if float(cta.get("start_seconds", 0.5)) != 0.5:
            raise ValueError("CTA文字必须与口播在0.5秒同步进入")
        cta.pop("blocked_reason", None)
        return cta
    except (ImportError, ValueError, KeyError) as e:
        if not isinstance(state.get("cta"), dict):
            state["cta"] = {}
        state["cta"]["blocked_reason"] = str(e)
        state["cta"]["voice_status"] = TRACK_BLOCKED
        raise ValueError(f"CTA语言阻断: {e}") from e


def require_voice(state):
    cta = ensure_cta(state)
    try:
        from cta_localization import validate_voiceover
        declared = state.get("voiceover_language")
        if not declared:
            raise ValueError("缺少明确的voiceover_language声明")
        validate_voiceover(cta, state.get("voiceover_path"), declared)
        probe_audio_duration(state["voiceover_path"])
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        cta["voice_status"] = TRACK_BLOCKED
        cta["blocked_reason"] = str(e)
        raise ValueError(f"口播阻断: {e}") from e
    cta["voice_status"] = "ready"
    return cta


def init_config(source_dir, output_dir, date_str, abbr="SYY", voiceover_path=None,
                workers=8, language=None, voiceover_language=None):
    source, output = Path(source_dir).resolve(), Path(output_dir).resolve()
    if not source.is_dir():
        raise ValueError(f"源文件夹不存在: {source}")
    if _inside(output, source) or _inside(source, output):
        raise ValueError("输出父目录必须与素材目录分离")
    edit = source / "edit"
    if (edit / STATE_FILE_NAME).exists():
        raise ValueError("状态文件已存在，禁止初始化覆盖")
    videos = sorted(f for f in source.iterdir() if f.is_file()
                    and f.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})
    if not videos:
        raise ValueError("源文件夹内未找到视频")
    state = {
        "version": "2.6", "created_at": datetime.now().isoformat(),
        "project": {"project_id": project_identity(source), "drama_name": source.name, "source_dir": str(source), "output_dir": str(output),
                    "edit_dir": str(edit), "export_dir": str(output / f"{source.name}-导出"),
                    "date": date_str, "abbr": abbr, "workers": workers, "language": language},
        "sources": [], "tracks": {t: TRACK_PENDING for t in TRACKS},
        "artifacts": {"transcriptions": None, "story_summary": None, "genre_diagnosis": None,
                      "highlights_json": None, "ranked_slots": None, "cta_master": None,
                      "cta_masters": {}, "cta_background": None, "pause_overlay": None,
                      "spinner_overlay": None, "freeze_tails_by_slot": {}, "cover_spec": None,
                      "cover_videos": [], "highlights_rendered": None, "final_200": None,
                      "final_210": None, "hook_type_labels": {}},
        "stats": {"source_count": len(videos), "total_duration_sec": 0,
                  "target_clips": 200, "target_total": 210, "hook_type_distribution": {}},
        "voiceover_path": voiceover_path, "voiceover_language": voiceover_language, "gates": {},
    }
    try:
        require_voice(state)
    except ValueError as e:
        state["tracks"]["B_masters"] = TRACK_BLOCKED
        state.setdefault("blockers", {})["B_masters"] = str(e)
    for video in videos:
        info = probe_video(video)
        state["sources"].append({"path": str(video), "name": video.name,
                                 "sha256": sha256_file(video),
                                 **(info or {"error": "无法探测"})})
        state["stats"]["total_duration_sec"] += info["duration"] if info else 0
    source_images = sorted(p for p in source.iterdir() if p.is_file() and
                           p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    state["cover_sources"] = [{"path": str(p), "name": p.name, "sha256": sha256_file(p)}
                              for p in source_images]
    validate_project_binding(state)
    edit.mkdir(parents=True, exist_ok=True)
    save_state(state)
    print(f"配置已生成: {edit / STATE_FILE_NAME}")
    return state


def load_state(edit_dir):
    state = read_json(Path(edit_dir) / STATE_FILE_NAME)
    validate_project_binding(state, edit_dir)
    state.setdefault("gates", {})
    state.setdefault("blockers", {})
    try:
        ensure_cta(state)
    except ValueError as e:
        state["tracks"]["B_masters"] = TRACK_BLOCKED
        state["blockers"]["B_masters"] = str(e)
    return state


def save_state(state):
    validate_project_binding(state)
    state["version"] = "2.6"
    state["updated_at"] = datetime.now().isoformat()
    with open(Path(state["project"]["edit_dir"]) / STATE_FILE_NAME, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def validate_video(path, check_audio=True, cover=False, max_duration=15.0, check_format=True):
    """逐条规格、音轨及完整音视频解码门禁；不会生成媒体。"""
    info = probe_video(path)
    issues = []
    if not info:
        return None, ["无法探测视频"]
    if check_format and (info["width"], info["height"]) != (720, 1280):
        issues.append("尺寸不是720x1280")
    if check_format and abs(info["fps"] - 30) > 0.01:
        issues.append("帧率不是30fps")
    if info["duration"] <= 0 or info["duration"] > max_duration + 0.001:
        issues.append(f"时长无效或超过{max_duration}秒: {info['duration']}")
    if cover and abs(info["duration"] - 10) > 0.1:
        issues.append("封面时长不是10秒")
    if check_audio and not info["has_audio"]:
        issues.append("缺少音轨")
    rc, _, err = run_quiet([
        ffmpeg(), "-hide_banner", "-v", "error", "-xerror", "-i", str(path),
        "-map", "0:v:0", "-map", "0:a?", "-f", "null", "-",
    ])
    if rc or err.strip():
        issues.append(f"完整解码失败: {err[-200:]}")
    return info, issues


def has_motion(path):
    """只向管道输出低分辨率帧哈希，拒绝静态黑底或伪造的静态旋转尾。"""
    rc, out, _ = run_quiet([
        ffmpeg(), "-v", "error", "-i", str(path), "-an", "-vf", "fps=6,scale=64:114",
        "-f", "framemd5", "-",
    ])
    hashes = {line.rsplit(",", 1)[-1].strip() for line in out.splitlines()
              if line.strip() and not line.startswith("#")}
    return rc == 0 and len(hashes) > 1


def cta_signature(state):
    cta = require_voice(state)
    payload = {"language": cta["language"], "locale": cta["locale"], "text": cta["text"],
               "lines": cta.get("lines"), "voice_sha256": sha256_file(state["voiceover_path"])}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def gate_record(paths, kind):
    return {"passed": True, "kind": kind, "checked_at": datetime.now().isoformat(),
            "sha256": {str(Path(p).resolve()): sha256_file(p) for p in paths}}


def gate_current(record, paths):
    if not isinstance(record, dict) or record.get("passed") is not True:
        return False
    expected = record.get("sha256", {})
    try:
        return len(expected) == len(paths) and all(
            expected.get(str(Path(p).resolve())) == sha256_file(p) for p in paths)
    except OSError:
        return False


def launch_cta_master(state):
    """仅用已配置的真实动态无CTA背景及明确匹配语言的口播。"""
    cta = require_voice(state)
    from cta_localization import cta_video_filter
    background = state["artifacts"].get("cta_background")
    if not background:
        raise ValueError("缺少artifacts.cta_background真实动态无CTA背景")
    if isinstance(background, dict) and background.get("contains_cta") is True:
        raise ValueError("CTA背景已含CTA，禁止重复叠加")
    bg_path = artifact_path(state, background)
    _, issues = validate_video(bg_path, check_audio=True, max_duration=float("inf"), check_format=False)
    if issues or not has_motion(bg_path):
        raise ValueError(f"CTA背景不是验收合格的有音轨动态视频: {issues}")
    voice = Path(state["voiceover_path"]).resolve()
    voice_duration = probe_audio_duration(voice)
    duration = math.ceil(max(5.0, 0.5 + voice_duration) * 30) / 30
    if duration > 12:
        raise ValueError("口播过长，无法为至少3秒高光保留15秒总长预算")
    key_data = {"cta": {k: v for k, v in cta.items() if k not in ("voice_status", "blocked_reason")},
                "voice_path": str(voice), "voice_sha256": sha256_file(voice),
                "voice_language": state["voiceover_language"], "background": str(bg_path.resolve()),
                "background_sha256": sha256_file(bg_path), "duration": duration, "version": "2.5"}
    cache_key = hashlib.sha256(json.dumps(key_data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    out_dir = Path(state["project"]["edit_dir"]) / "cta_master_pregen" / cta["locale"]
    out_file = out_dir / f"CTA_{cache_key}.mp4"
    metadata = {"language": cta["language"], "locale": cta["locale"], "cache_key": cache_key,
                "voice_sha256": sha256_file(voice), "voice_path": str(voice), "text": cta["text"]}
    if out_file.exists():
        _, errors = validate_video(out_file)
        if errors:
            raise ValueError(f"已有CTA缓存未通过验收，禁止覆盖: {errors}")
        metadata["sha256"] = sha256_file(out_file)
        return {"cta_master": str(out_file), "cta_master_config": metadata}
    out_dir.mkdir(parents=True, exist_ok=True)
    vf = cta_video_filter(cta, cta_y=700, add_text=True)
    fade_out = max(0.0, voice_duration - 0.03)
    filters = (
        f"[0:v]{vf},trim=duration={duration},setpts=PTS-STARTPTS[v];"
        f"[0:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.25,"
        f"apad,atrim=duration={duration},asetpts=PTS-STARTPTS[bg];"
        f"[1:a]aresample=44100,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out}:d=0.03,"
        f"adelay=500|500,apad,atrim=duration={duration}[vo];"
        "[bg][vo]amix=inputs=2:duration=longest:normalize=0[a]"
    )
    rc, _, err = run_quiet([
        ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-stream_loop", "-1", "-i", str(bg_path),
        "-i", str(voice), "-filter_complex", filters, "-map", "[v]", "-map", "[a]",
        "-t", str(duration), "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p", str(out_file),
    ])
    _, errors = validate_video(out_file) if rc == 0 else (None, [err[-300:]])
    if errors:
        raise ValueError(f"CTA母版生成或验收失败: {errors}")
    metadata["sha256"] = sha256_file(out_file)
    return {"cta_master": str(out_file), "cta_master_config": metadata}


def launch_pause_templates(state):
    """只登记已有图标；图标不等于已验收片尾，更不伪造动态旋转圈。"""
    artifacts = state["artifacts"]
    return {key: artifacts[key] for key in ("pause_overlay", "spinner_overlay")
            if artifacts.get(key) and artifact_path(state, artifacts[key]).exists()}


def launch_cover_spec(state):
    ensure_cta(state)
    spec_path = Path(state["project"]["edit_dir"]) / "cover_video_spec.json"
    if spec_path.exists():
        spec = read_json(spec_path)
        if spec.get("drama_name") != state["project"]["drama_name"] or spec.get("project_id") != state["project"]["project_id"]:
            raise ValueError("已有封面规格不属于本剧，禁止复用")
        return {"cover_spec": str(spec_path)}
    script = SCRIPT_DIR / "generate_cover_videos.py"
    rc, _, err = run_quiet([
        sys.executable, str(script), "spec", "--drama", state["project"]["drama_name"],
        "--output", str(spec_path), "--language", state["cta"]["locale"],
        "--project-id", state["project"]["project_id"],
    ])
    if rc or not spec_path.exists():
        raise ValueError(f"封面规格生成失败: {err[-300:]}")
    return {"cover_spec": str(spec_path)}


def _transcript_words(path, duration, expected_source_sha256):
    data = read_json(path)
    if not isinstance(data, dict) or data.get("source_sha256") != expected_source_sha256:
        raise ValueError(f"逐词转写缺少匹配的源片SHA256，不能证明来源，禁止自动选点: {path}")
    if isinstance(data, dict) and isinstance(data.get("words"), list):
        words = data["words"]
    elif isinstance(data, dict) and isinstance(data.get("segments"), list):
        words = [word for segment in data["segments"] for word in segment.get("words", [])]
    else:
        raise ValueError(f"逐词转写缺少words: {path}")
    words = [word for word in words if word.get("type", "word") == "word"]
    if not words:
        raise ValueError(f"逐词转写没有对白词，禁止以音效代替高光: {path}")
    zero_duration = [word for word in words if isinstance(word, dict) and "start" in word and "end" in word
                     and float(word["end"]) <= float(word["start"])]
    if zero_duration:
        raise ValueError(f"逐词转写含{len(zero_duration)}个零时长词，词界不能证明对白完整，禁止自动选点: {path}")
    previous = 0.0
    parsed = []
    for word in words:
        if not isinstance(word, dict) or not ("word" in word or "text" in word):
            raise ValueError(f"转写不是逐词数据: {path}")
        start, end = float(word["start"]), float(word["end"])
        if not (math.isfinite(start) and math.isfinite(end) and previous <= start < end <= duration):
            raise ValueError(f"转写词时间无序、重叠或超过源片: {path}")
        if not str(word.get("word", word.get("text", ""))).strip():
            raise ValueError(f"转写包含空词: {path}")
        parsed.append((start, end))
        previous = end
    return parsed


def build_auto_highlight_plan(state):
    """仅证明词界及时间轴去重；ASR不能证明剧情、事件或审美合格。"""
    project_id = validate_project_binding(state)
    records = sorted(state["sources"], key=lambda r: r["name"])
    if len(records) != 15 or len({Path(r["name"]).stem for r in records}) != 15:
        raise ValueError("自动计划要求本剧顶层恰好15条不同源片")
    edit = Path(state["project"]["edit_dir"]).resolve()
    candidates = []
    transcripts = {}
    for record in records:
        source = Path(record["path"]).resolve()
        duration = float(record.get("duration", 0))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"源片缺少有效时长: {source}")
        transcript = require_in_edit(state, edit / "transcripts_verified" / f"{source.stem}.json")
        words = _transcript_words(transcript, duration, record["sha256"])
        transcripts[source.name] = sha256_file(transcript)
        # 每个起词选择最早满足3秒的完整末词，以结束时间优先做区间调度。
        end_index = 0
        for first, (word_start, _) in enumerate(words):
            if word_start < 0.03 or (first and word_start - words[first - 1][1] < 0.03):
                continue
            start = round(word_start - 0.03, 6)
            end_index = max(end_index, first)
            while end_index < len(words) and (words[end_index][1] + 0.03 - start < 3 - 1e-9
                    or (end_index + 1 < len(words) and words[end_index + 1][0] - words[end_index][1] < 0.03)):
                end_index += 1
            if end_index == len(words):
                break
            word_end = words[end_index][1]
            if word_end + 0.03 > duration or word_end + 0.03 - start >= 8:
                continue
            end = round(word_end + 0.03, 6)
            candidates.append((str(source), start, end, first, end_index))
    # 最早结束的区间优先，保证在可用时间段中尽量多选不重叠候选。
    candidates.sort(key=lambda c: (c[0], c[2], c[1]))
    chosen_by_source, previous_end = {str(Path(r["path"]).resolve()): [] for r in records}, {}
    for candidate in candidates:
        source, start, end, _, _ = candidate
        if start < previous_end.get(source, 0) - 1e-9:
            continue
        chosen_by_source[source].append(candidate)
        previous_end[source] = end
    chosen = []
    for position in range(max(map(len, chosen_by_source.values()))):
        for record in records:
            source = str(Path(record["path"]).resolve())
            if position < len(chosen_by_source[source]):
                chosen.append(chosen_by_source[source][position])
                if len(chosen) == 200:
                    break
        if len(chosen) == 200:
            break
    if len(chosen) < 100:
        raise ValueError(f"本剧只有{len(chosen)}段词界完整且非重叠的不同候选，不足100，禁止微移凑数")
    highlights = []
    for number, (source, start, end, first, last) in enumerate(chosen, 1):
        highlights.append({"clip_id": f"auto_{number:03d}", "source": source,
                           "source_sha256": next(r["sha256"] for r in records if str(Path(r["path"]).resolve()) == source),
                           "start": start, "end": end, "first_word": first, "last_word": last})
    slots = []
    for index in range(1, 201):
        style = "dynamic" if index % 2 else ("pause" if index % 4 == 2 else "spinner")
        # 先让每个槽位使用不同候选；不足时从动态槽位复用到单个暂停型槽位。
        if index % 2:
            highlight = highlights[(index - 1) // 2]
        else:
            unique_even = len(highlights) - 100
            even_index = index // 2 - 1
            highlight = (highlights[100 + even_index] if even_index < unique_even
                         else highlights[even_index - unique_even])
        slots.append({"index": index, "style": style, "clip_id": highlight["clip_id"]})
    return {"project_id": project_id, "plan_type": "asr_word_boundary_provisional_v1",
            "content_review": "未人工核审；ASR无法证明剧情高光、事件去重或看点合格",
            "distinct_time_ranges": len(highlights), "source_sha256": {r["name"]: r["sha256"] for r in records},
            "transcript_sha256": transcripts, "highlights": highlights, "slots": slots}


def create_auto_highlight_plan(state):
    plan = build_auto_highlight_plan(state)  # 全量检查完成后才允许写入。
    edit = Path(state["project"]["edit_dir"]).resolve()
    path = edit / "auto_highlight_plan.json"
    artifacts = state["artifacts"]
    if path.exists() or artifacts.get("ranked_slots") or artifacts.get("highlights_json"):
        raise ValueError("本剧已有高光计划或排名，禁止自动覆盖")
    with open(path, "x", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
    artifacts["highlights_json"] = str(path)
    artifacts["ranked_slots"] = str(path)
    save_state(state)
    return path, plan


def validate_auto_plan(state, data, plan_path=None):
    auto_path = Path(state["project"]["edit_dir"]).resolve() / "auto_highlight_plan.json"
    if (plan_path is not None and Path(plan_path).resolve() == auto_path
            or state.get("artifacts", {}).get("ranked_slots") == str(auto_path)):
        if data.get("plan_type") != "asr_word_boundary_provisional_v1":
            raise ValueError("本剧自动计划标记缺失或被篡改")
    if data.get("plan_type") == "asr_word_boundary_provisional_v1":
        if data != build_auto_highlight_plan(state):
            raise ValueError("自动高光计划与本剧转写、源SHA或槽位映射不一致")
    return data


def validate_highlight_items(state, items):
    """Check every planned clip against this drama's pinned top-level source manifest."""
    validate_project_binding(state)
    manifest = {str(Path(r["path"]).resolve()): r for r in state["sources"]}
    for item in items:
        source = item.get("source")
        if not source or str(Path(source).resolve()) not in manifest:
            raise ValueError(f"高光引用不属于本剧源素材: {source}")
        if sha256_file(source) != manifest[str(Path(source).resolve())]["sha256"]:
            raise ValueError(f"高光源素材SHA256变化: {source}")
    return len(items)


def validate_parallel_batch(state, items, output_dir):
    """A single-drama render batch must be sealed before worker submission."""
    validate_highlight_items(state, items)
    seen = {}
    for item in items:
        clip_id = str(item.get("clip_id", ""))
        if not clip_id or clip_id in (".", "..") or Path(clip_id).name != clip_id or "\\" in clip_id or "/" in clip_id:
            raise ValueError("clip_id必须是安全文件名")
        start, end = float(item["start"]), float(item["end"])
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start and 3 <= end - start < 8):
            raise ValueError("高光起止时间必须有效且时长至少3秒、严格小于8秒")
        source = next(r for r in state["sources"] if Path(r["path"]).resolve() == Path(item["source"]).resolve())
        if "duration" in source and end > float(source["duration"]):
            raise ValueError("高光剪点超过源片时长")
        if clip_id in seen and seen[clip_id] != item:
            raise ValueError(f"同一clip_id对应不同高光: {clip_id}")
        seen[clip_id] = item
    output_dir = Path(output_dir).resolve()
    if output_dir != Path(state["project"]["edit_dir"]).resolve() / "render":
        raise ValueError("高光输出不在本剧edit/render")
    return len(items)


def render_highlight_batch(items, output_dir, workers=8, state=None):
    if state is None:
        raise ValueError("缺少项目身份，禁止无剧目归属的并行渲染")
    validate_parallel_batch(state, items, output_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    unique = {}
    for item in items:
        clip_id = str(item["clip_id"])
        if Path(clip_id).name != clip_id or clip_id in ("", ".", ".."):
            raise ValueError("clip_id必须是安全文件名")
        if clip_id in unique and unique[clip_id] != item:
            raise ValueError(f"同一clip_id对应不同高光: {clip_id}")
        unique[clip_id] = item

    def render_one(item):
        dst = output_dir / f"{item['clip_id']}.mp4"
        duration = float(item["end"]) - float(item["start"])
        if not 3 <= duration < 8:
            raise ValueError("高光时长必须至少3秒且严格小于8秒")
        if dst.exists():
            _, errors = validate_video(dst)
            if errors:
                raise ValueError(f"已有高光未通过验收，禁止覆盖: {dst}: {errors}")
            return {"clip_id": item["clip_id"], "path": str(dst), "status": "cached"}
        rc, _, err = run_quiet([
            ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-ss", str(item["start"]),
            "-i", str(item["source"]), "-t", str(duration), "-map", "0:v:0", "-map", "0:a:0",
            "-vf", "fps=30,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac",
            "-ar", "44100", "-ac", "2", "-b:a", "128k", "-movflags", "+faststart", str(dst),
        ])
        _, errors = validate_video(dst) if not rc else (None, [err[-200:]])
        if errors:
            raise ValueError(str(errors))
        return {"clip_id": item["clip_id"], "path": str(dst), "status": "rendered"}
    return parallel_items(list(unique.values()), render_one, workers)


def parallel_items(items, callback, workers):
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(callback, item): item for item in items}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as e:
                errors.append({"item": futures[future], "error": str(e)})
    return results, errors


def standard_name(state, index, style):
    p = state["project"]
    label = "10秒封面素材" if style == "cover" else STYLE_NAMES[style]
    name = f"{p['drama_name']}-{p['date']}-{label}-{p['abbr']}-{index:03d}.mp4"
    if Path(name).name != name or "/" in name or "\\" in name or not NAME_PATTERN.fullmatch(name):
        raise ValueError("剧名、日期或缩写不能构成安全的标准交付文件名")
    return name


def load_ranked_slots(state):
    validate_project_binding(state)
    value = state["artifacts"].get("ranked_slots")
    data = value if isinstance(value, (list, dict)) else read_json(require_in_edit(state, artifact_path(state, value)))
    if not isinstance(data, dict) or data.get("project_id") != state["project"]["project_id"]:
        raise ValueError("高光槽位计划缺少本剧身份或引用了另一部剧")
    validate_auto_plan(state, data, artifact_path(state, value) if not isinstance(value, (list, dict)) else None)
    slots = data.get("slots", data.get("ranked_slots"))
    if not isinstance(slots, list) or len(slots) != 200:
        raise ValueError("ranked_slots必须明确列出200个槽位，不能把不同高光数当槽位数")
    masters = data.get("masters", {}) if isinstance(data, dict) else {}
    normalized = []
    for slot in slots:
        index = int(slot.get("global_index", slot.get("slot_id", slot.get("rank", slot.get("index", 0)))))
        style = slot.get("style", slot.get("type"))
        if style not in STYLE_NAMES:
            raise ValueError(f"槽位{index}缺少有效style(dynamic/pause/spinner)")
        master = slot.get("master")
        group = masters.get(str(master), {}) if isinstance(masters, dict) else {}
        normalized.append({**group, **slot, "index": index, "style": style})
    if sorted(s["index"] for s in normalized) != list(range(1, 201)):
        raise ValueError("槽位序号必须完整且唯一地覆盖001..200")
    counts = {style: sum(s["style"] == style for s in normalized) for style in STYLE_NAMES}
    if counts != {"dynamic": 100, "pause": 50, "spinner": 50}:
        raise ValueError(f"槽位类型分布错误: {counts}")
    return sorted(normalized, key=lambda s: s["index"])


def slot_inputs(state, slot):
    artifacts = state["artifacts"]
    value = slot.get("render_path") or slot.get("highlight_path") or slot.get("render")
    if not value:
        clip_id = slot.get("clip_id", slot.get("highlight_id", slot.get("master")))
        if clip_id is None or Path(str(clip_id)).name != str(clip_id):
            raise ValueError(f"槽位{slot['index']}缺少有效高光引用")
        rendered = artifacts.get("highlights_rendered")
        render_dir = artifact_path(state, rendered) if isinstance(rendered, str) else Path(state["project"]["edit_dir"]) / "render"
        value = render_dir / f"{clip_id}.mp4"
    highlight = require_in_edit(state, artifact_path(state, value))
    style = slot["style"]
    if style == "dynamic":
        masters = artifacts.get("cta_masters", {})
        tail_value = masters.get(str(slot.get("master"))) or artifacts.get("cta_master")
        if not tail_value:
            raise ValueError(f"槽位{slot['index']}缺少对应CTA母版")
    else:
        tail_value = artifacts.get("freeze_tails_by_slot", {}).get(str(slot["index"]))
        if not tail_value:
            raise ValueError(f"槽位{slot['index']}缺少{style}已验收定格尾；禁止用CTA代替")
    tail = require_in_edit(state, artifact_path(state, tail_value))
    h_info, errors = validate_video(highlight)
    t_info, tail_errors = validate_video(tail, check_audio=style == "dynamic")
    if errors or tail_errors:
        raise ValueError(f"槽位{slot['index']}输入验收失败: {errors + tail_errors}")
    if not 3 <= h_info["duration"] < 8:
        raise ValueError(f"槽位{slot['index']}高光须至少3秒且严格小于8秒")
    if h_info["duration"] + t_info["duration"] > 15.001:
        raise ValueError(f"槽位{slot['index']}高光加片尾超过15秒，禁止截断口播")
    if style == "dynamic":
        metadata = tail_value if isinstance(tail_value, dict) else artifacts.get("cta_master_configs", {}).get(str(slot.get("master")))
        metadata = metadata or (artifacts.get("cta_master_config") if str(tail_value) == str(artifacts.get("cta_master")) else None)
        cta = state["cta"]
        if not metadata or metadata.get("language") != cta["language"] or metadata.get("locale") != cta["locale"]:
            raise ValueError(f"槽位{slot['index']}CTA母版缺少匹配的语言验收配置")
        if metadata.get("sha256") != sha256_file(tail):
            raise ValueError(f"槽位{slot['index']}CTA母版内容与验收配置哈希不一致")
        if metadata.get("text") != cta["text"] or metadata.get("voice_sha256") != sha256_file(state["voiceover_path"]):
            raise ValueError(f"槽位{slot['index']}CTA母版文案或口播与当前配置不一致")
        if t_info["duration"] + 0.001 < max(5.0, 0.5 + probe_audio_duration(state["voiceover_path"])):
            raise ValueError(f"槽位{slot['index']}CTA母版过短，会截断口播")
        if not has_motion(tail):
            raise ValueError(f"槽位{slot['index']}CTA母版没有真实动态背景")
    if style != "dynamic":
        gate = tail_value.get("gate") if isinstance(tail_value, dict) else None
        gate = gate or artifacts.get("freeze_tail_gates_by_slot", {}).get(str(slot["index"]))
        if not gate_current(gate, [tail]):
            raise ValueError(f"槽位{slot['index']}缺少与文件SHA256绑定的定格尾验收gate")
        if style == "spinner" and (gate.get("rotating") is not True or not has_motion(tail)):
            raise ValueError(f"槽位{slot['index']}没有真正动态旋转的验收证据")
    return highlight, tail


def concat_final_clip(highlight_path, cta_path, output_path):
    h_info, t_info = probe_video(highlight_path), probe_video(cta_path)
    if not h_info or not t_info or not h_info["has_audio"]:
        return False, "高光或片尾不可读，或原高光缺少音轨"
    if h_info["duration"] + t_info["duration"] > 15.001:
        return False, "高光与片尾合计超过15秒"
    if Path(output_path).exists():
        return False, "目标已存在，禁止自动覆盖"
    filters = (
        "[0:v]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
        "setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v0];"
        "[1:v]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
        "setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v1];"
        "[0:a]aresample=44100,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a0];"
    )
    if t_info["has_audio"]:
        filters += "[1:a]aresample=44100,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a1];"
    else:
        filters += f"anullsrc=r=44100:cl=stereo,atrim=duration={t_info['duration']},asetpts=PTS-STARTPTS[a1];"
    filters += "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
    rc, _, err = run_quiet([
        ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-i", str(highlight_path), "-i", str(cta_path),
        "-filter_complex", filters, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-ar", "44100", "-ac", "2",
        "-b:a", "128k", "-movflags", "+faststart", str(output_path),
    ])
    return rc == 0, err[-200:] if rc else None


def batch_concat_final(state, workers=4):
    """严格按200个排名槽位拼接；预检查全部片尾后才允许开始渲染。"""
    validate_project_binding(state)
    try:
        require_voice(state)
        slots = load_ranked_slots(state)
        inputs = {s["index"]: slot_inputs(state, s) for s in slots}
    except (ValueError, OSError, KeyError) as e:
        state["tracks"]["D_render"] = TRACK_BLOCKED
        state.setdefault("blockers", {})["D_render"] = str(e)
        return [], [{"error": str(e)}]
    final_dir = Path(state["project"]["edit_dir"]) / "render" / "final"
    final_dir.mkdir(parents=True, exist_ok=True)

    def concat_one(slot):
        index = slot["index"]
        highlight, tail = inputs[index]
        out = final_dir / standard_name(state, index, slot["style"])
        key = hashlib.sha256((sha256_file(highlight) + sha256_file(tail)).encode()).hexdigest()
        old = state.setdefault("concat_cache", {}).get(str(index), {})
        if out.exists():
            if old.get("input_key") != key or not gate_current(old.get("gate"), [out]):
                raise ValueError(f"已有成片缺少匹配缓存门禁，禁止覆盖: {out}")
            status = "cached"
        else:
            ok, err = concat_final_clip(highlight, tail, out)
            if not ok:
                raise ValueError(err)
            status = "concat"
        _, errors = validate_video(out)
        if errors:
            raise ValueError(f"成片验收失败: {out.name}: {errors}")
        return {"slot_id": index, "style": slot["style"], "output": str(out), "status": status,
                "input_key": key, "gate": gate_record([out], "concat")}
    results, errors = parallel_items(slots, concat_one, workers)
    for result in results:
        state.setdefault("concat_cache", {})[str(result["slot_id"])] = result
    if len(results) == 200 and not errors:
        audit = audit_clips(final_dir, 200, project=state["project"])
        if audit["issues"]:
            errors.append({"error": audit["issues"]})
        else:
            state["artifacts"]["final_200"] = str(final_dir)
            state.setdefault("gates", {})["D_render"] = gate_record([r["output"] for r in results], "highlight_200")
            state["gates"]["D_render"]["cta_signature"] = cta_signature(state)
    state["tracks"]["D_render"] = TRACK_DONE if len(results) == 200 and not errors else TRACK_BLOCKED
    return results, errors


def audit_paths(paths, expected_count=210, check_audio=True, project=None):
    paths = [Path(p) for p in paths]
    issues, samples, durations = [], [], []
    if expected_count not in (200, 210):
        issues.append("仅支持200阶段审计或210完整交付审计")
    if len(paths) != expected_count:
        issues.append(f"数量不匹配: 期望{expected_count}, 实际{len(paths)}")
    indices, distribution = [], {"dynamic": 0, "pause": 0, "spinner": 0, "cover": 0}
    name_groups = set()
    passed = 0
    for path in paths:
        item_issues = []
        match = NAME_PATTERN.fullmatch(path.name)
        cover = False
        if not match:
            item_issues.append("命名不符合交付标准")
        else:
            title, date, label, abbr, number = match.groups()
            index = int(number)
            indices.append(index)
            name_groups.add((title, date, abbr))
            cover = label == "10秒封面素材"
            style = "cover" if cover else next(k for k, v in STYLE_NAMES.items() if v == label)
            distribution[style] += 1
            if (cover and not 201 <= index <= 210) or (not cover and not 1 <= index <= 200):
                item_issues.append("序号与类型不匹配")
            if project and (title, date, abbr) != (project["drama_name"], project["date"], project["abbr"]):
                item_issues.append("剧名、日期或人名缩写不匹配")
        try:
            info, errors = validate_video(path, check_audio=check_audio, cover=cover)
            item_issues.extend(errors)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            info = None
            item_issues.append(f"验收异常: {e}")
        if info:
            durations.append(info["duration"])
        if item_issues:
            issues.append(f"{path.name}: {'; '.join(item_issues)}")
        else:
            passed += 1
        samples.append({"file": path.name, "info": info, "issues": item_issues})
    if sorted(indices) != list(range(1, expected_count + 1)):
        issues.append(f"序号不完整或重复，应为001..{expected_count}")
    expected_distribution = {"dynamic": 100, "pause": 50, "spinner": 50, "cover": 10 if expected_count == 210 else 0}
    if distribution != expected_distribution:
        issues.append(f"类型分布不符: {distribution}")
    if len(name_groups) != 1:
        issues.append("交付混入不同剧名、日期或人名缩写")
    return {"total": len(paths), "expected": expected_count, "checked": len(paths), "sampled": len(paths),
            "passed": passed, "issues": issues, "warnings": [], "samples": samples,
            "distribution": distribution, "complete_delivery": expected_count == 210 and not issues and check_audio,
            "duration_stats": {"min": min(durations, default=0), "max": max(durations, default=0),
                               "avg": sum(durations) / len(durations) if durations else 0}}


def audit_clips(render_dir, expected_count=210, check_audio=True, project=None):
    return audit_paths(sorted(Path(render_dir).glob("*.mp4")), expected_count, check_audio, project)


def completed_covers(state):
    validate_project_binding(state)
    spec_value = state["artifacts"].get("cover_spec")
    if not spec_value:
        raise ValueError("缺少cover_spec以及10条真实完成封面")
    spec = read_json(require_in_edit(state, artifact_path(state, spec_value)))
    if spec.get("drama_name") != state["project"]["drama_name"] or spec.get("project_id") != state["project"]["project_id"]:
        raise ValueError("封面规格与当前剧目身份不一致")
    cta = ensure_cta(state)
    spec_cta = spec.get("cta", {})
    if spec_cta.get("language") != cta["language"] or spec_cta.get("locale") != cta["locale"]:
        raise ValueError("封面spec缺少匹配的本地化CTA语言配置")
    declared = spec.get("voiceover_language")
    if not declared:
        raise ValueError("封面spec缺少明确的voiceover_language，不能验收旧英语口播")
    from cta_localization import validate_voiceover
    validate_voiceover(cta, state.get("voiceover_path"), declared)
    if spec.get("status") != "complete" or spec_cta.get("text") != cta["text"] or spec_cta.get("lines") != cta["lines"]:
        raise ValueError("封面尚未完成或CTA文案与项目配置不一致")
    voice_hash = sha256_file(state["voiceover_path"])
    records = spec.get("cover_videos", [])
    if len(records) != 10 or sorted(int(r.get("global_index", 0)) for r in records) != list(range(201, 211)):
        raise ValueError("封面spec必须完整且唯一列出201..210")
    paths = []
    for record in sorted(records, key=lambda r: int(r["global_index"])):
        path = require_in_edit(state, artifact_path(state, record.get("final_output")))
        if not path.is_file():
            raise ValueError(f"封面尚未真实完成: {record['global_index']}")
        if path.name != standard_name(state, int(record["global_index"]), "cover"):
            raise ValueError(f"封面命名不合规: {path.name}")
        if (record.get("status") != "complete" or record.get("cta_language") != cta["language"]
                or record.get("voiceover_language") != cta["language"]
                or record.get("voiceover_sha256") != voice_hash
                or record.get("final_sha256") != sha256_file(path)):
            raise ValueError(f"封面{record['global_index']}缺少与当前同语种口播及成片绑定的验收记录")
        paths.append(path)
    return paths


def final_highlights(state):
    value = state["artifacts"].get("final_200")
    if not value:
        raise ValueError("缺少已完成final_200；render-batch不能替代成片")
    values = value if isinstance(value, list) else sorted(artifact_path(state, value).glob("*.mp4"))
    return [require_in_edit(state, artifact_path(state, item)) for item in values]


def preflight_copy(paths, target):
    target = Path(target)
    if target.exists() and not target.is_dir():
        raise ValueError(f"目标不是目录: {target}")
    names = {p.name for p in paths}
    if len(names) != len(paths):
        raise ValueError("交付文件名重复")
    hashes = {p.name: sha256_file(p) for p in paths}
    if target.exists():
        for existing in target.iterdir():
            if not existing.is_file() or existing.name not in names:
                raise ValueError(f"目标含额外文件或子目录，停止交付: {existing}")
            if sha256_file(existing) != hashes[existing.name]:
                raise ValueError(f"目标已有不同内容，禁止覆盖: {existing}")
    return hashes


def copy_verified(paths, target, hashes):
    """以独占创建防止检查后覆盖；同名同哈希才复用。"""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    delivered = []
    for src in paths:
        dst = target / src.name
        if dst.exists():
            if not dst.is_file() or sha256_file(dst) != hashes[src.name]:
                raise ValueError(f"目标内容已变化，停止交付: {dst}")
        else:
            with open(src, "rb") as inp, open(dst, "xb") as out:
                shutil.copyfileobj(inp, out)
        if sha256_file(src) != hashes[src.name] or sha256_file(dst) != hashes[src.name]:
            raise ValueError(f"SHA256核验失败: {dst}")
        delivered.append(str(dst))
    if {p.name for p in target.iterdir()} != set(hashes):
        raise ValueError("交付目录在复制期间出现额外文件")
    return delivered


def deliver_clips(source_dir, export_dir, dry_run=False):
    """Legacy directory-only delivery has no drama identity and must not bypass binding."""
    raise ValueError("deliver缺少剧目身份绑定；仅允许通过本剧状态的finalize交付")


def finalize_delivery(state, export_dir=None, dry_run=False):
    """先只读验证全部210条，再在edit汇集、复制单一导出目录并核验哈希。"""
    if dry_run:
        state = copy.deepcopy(state)
    try:
        validate_project_binding(state)
        require_voice(state)
        highlights, covers = final_highlights(state), completed_covers(state)
        if (not gate_current(state.get("gates", {}).get("D_render"), highlights)
                or state["gates"]["D_render"].get("cta_signature") != cta_signature(state)):
            raise ValueError("final_200缺少与200条SHA256及当前CTA语言/文案/口播绑定的D_render gate，请先完成concat-final门禁")
        audit = audit_paths(highlights + covers, 210, project=state["project"])
        if audit["issues"]:
            raise ValueError(f"210条交付门禁失败: {audit['issues']}")
        slots = load_ranked_slots(state)
        expected_names = {standard_name(state, s["index"], s["style"]) for s in slots}
        if {p.name for p in highlights} != expected_names:
            raise ValueError("final_200与ranked_slots的槽位类型或命名不一致")
        paths = highlights + covers
        assembled = Path(state["project"]["edit_dir"]) / "final_210"
        target = Path(export_dir or state["project"]["export_dir"]).resolve()
        if target != Path(state["project"]["export_dir"]).resolve():
            raise ValueError("禁止覆盖本剧绑定的导出目录；改位置须新建独立项目")
        hashes = preflight_copy(paths, assembled)
        preflight_copy(paths, target)
        if dry_run:
            return {"dry_run": True, "count": 210, "assembled_dir": str(assembled),
                    "export_dir": str(target), "audit": audit, "sha256": hashes}
        copy_verified(paths, assembled, hashes)
        delivered = copy_verified([assembled / p.name for p in paths], target, hashes)
        state["artifacts"].update({"final_210": str(assembled), "cover_videos": [str(p) for p in covers]})
        state.setdefault("gates", {}).update({
            "D_render": gate_record(highlights, "highlight_200"),
            "C_covers": gate_record(covers, "cover_10"),
            "E_deliver": gate_record(delivered, "delivery_210"),
        })
        state["gates"]["D_render"]["cta_signature"] = cta_signature(state)
        state["gates"]["C_covers"]["cta_signature"] = cta_signature(state)
        for track in ("C_covers", "D_render", "E_deliver"):
            state["tracks"][track] = TRACK_DONE
            state.setdefault("blockers", {}).pop(track, None)
        state["delivery"] = {"export_dir": str(target), "count": 210, "sha256": hashes}
        save_state(state)
        return {"dry_run": False, "count": 210, "delivered": delivered, "audit": audit}
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as e:
        if not dry_run:
            reconcile_tracks(state)
            state["tracks"]["E_deliver"] = TRACK_BLOCKED
            state.setdefault("blockers", {})["E_deliver"] = str(e)
            save_state(state)
        raise


def reconcile_tracks(state):
    """状态展示不写盘；没有与真实文件绑定的门禁永不显示done。"""
    for track, getter in (("C_covers", completed_covers), ("D_render", final_highlights)):
        try:
            paths = getter(state)
            expected = 10 if track == "C_covers" else 200
            gate = state.get("gates", {}).get(track)
            if (len(paths) != expected or not gate_current(gate, paths)
                    or gate.get("cta_signature") != cta_signature(state)):
                raise ValueError("缺少与当前CTA及全部文件绑定的逐条验收门禁，需运行concat-final/finalize")
            state["tracks"][track] = TRACK_DONE
        except (ValueError, OSError, KeyError) as e:
            state["tracks"][track] = TRACK_BLOCKED
            state.setdefault("blockers", {})[track] = str(e)
    gate = state.get("gates", {}).get("E_deliver", {})
    export = Path(state.get("delivery", {}).get("export_dir", state["project"]["export_dir"]))
    paths = sorted(export.glob("*.mp4"))
    if len(paths) != 210 or not gate_current(gate, paths) or any(
            state["tracks"][t] != TRACK_DONE for t in ("C_covers", "D_render")):
        state["tracks"]["E_deliver"] = TRACK_BLOCKED
        state.setdefault("blockers", {})["E_deliver"] = "尚未完成210条全量验收及SHA256交付"
    return state


def print_status(edit_dir):
    state = reconcile_tracks(load_state(edit_dir))
    print(f"管道 v2.5: {state['project']['drama_name']}")
    for track, label in TRACKS.items():
        status = state["tracks"].get(track, TRACK_PENDING)
        print(f"{track} {label}: {status}")
        if state.get("blockers", {}).get(track):
            print(f"  阻断: {state['blockers'][track]}")
    print(f"CTA: {json.dumps(state.get('cta', {}), ensure_ascii=False)}")


def main():
    parser = argparse.ArgumentParser(description="短剧广告五轨并发编排器 v2.5")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="初始化，不覆盖已有状态")
    init.add_argument("--source", required=True)
    init.add_argument("--output", required=True)
    init.add_argument("--date", required=True)
    init.add_argument("--abbr", default="SYY")
    init.add_argument("--voiceover")
    init.add_argument("--language", help="素材语言或locale，未知/冲突时阻断")
    init.add_argument("--voiceover-language", help="口播明确声明的语言或locale")
    init.add_argument("--workers", type=int, default=8)
    for command in ("status", "launch-background", "concat-final", "render-batch", "finalize", "assemble", "plan-auto"):
        p = sub.add_parser(command)
        p.add_argument("--edit", required=True)
        if command in ("concat-final", "render-batch"):
            p.add_argument("--workers", type=int, default=8)
        if command == "render-batch":
            p.add_argument("--clips", required=True)
            p.add_argument("--batch-size", type=int, default=50)
            p.add_argument("--json", action="store_true")
            p.add_argument("--checkpoint")
        if command in ("finalize", "assemble"):
            p.add_argument("--export")
            p.add_argument("--dry-run", action="store_true")
    batch = sub.add_parser("preflight-batch", help="只读校验全部剧目映射，成功后才允许自行并行调度")
    batch.add_argument("--edits", nargs="+", required=True, help="各剧独立edit目录；无一通过则不放行")
    audit = sub.add_parser("audit", help="默认210条完整审计，200仅阶段审计")
    audit.add_argument("--render-dir", required=True)
    audit.add_argument("--count", type=int, choices=(200, 210), default=210)
    audit.add_argument("--no-audio", action="store_true", help="仅诊断，不能算完整交付")
    deliver = sub.add_parser("deliver", help="仅接受通过完整210条门禁的目录")
    deliver.add_argument("--render-dir", required=True)
    deliver.add_argument("--export", required=True)
    deliver.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "init":
            init_config(args.source, args.output, args.date, args.abbr, args.voiceover,
                        args.workers, args.language, args.voiceover_language)
        elif args.command == "preflight-batch":
            states = [load_state(edit) for edit in args.edits]
            validate_batch_bindings(states)
            print(json.dumps({"preflight": "passed", "dramas": [
                {"project_id": s["project"]["project_id"],
                 "source_dir": s["project"]["source_dir"],
                 "edit_dir": s["project"]["edit_dir"],
                 "export_dir": s["project"]["export_dir"]} for s in states]},
                ensure_ascii=False, indent=2))
        elif args.command == "status":
            print_status(args.edit)
        elif args.command == "launch-background":
            state = load_state(args.edit)
            failures = {}
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures = {pool.submit(launch_cta_master, state): "B_masters",
                           pool.submit(launch_pause_templates, state): "B_templates",
                           pool.submit(launch_cover_spec, state): "C_covers"}
                for future in as_completed(futures):
                    track = futures[future]
                    try:
                        state["artifacts"].update(future.result())
                    except Exception as e:
                        failures[track] = str(e)
            if "B_masters" not in failures and state["artifacts"].get("cta_master"):
                state["tracks"]["B_masters"] = TRACK_DONE
                state.setdefault("blockers", {}).pop("B_masters", None)
            else:
                state["tracks"]["B_masters"] = TRACK_BLOCKED
                state.setdefault("blockers", {})["B_masters"] = failures.get("B_masters", "CTA母版未完成")
            reconcile_tracks(state)
            save_state(state)
            print(json.dumps({"failures": failures, "tracks": state["tracks"]}, ensure_ascii=False, indent=2))
        elif args.command == "plan-auto":
            state = load_state(args.edit)
            path, plan = create_auto_highlight_plan(state)
            print(json.dumps({"plan": str(path), "project_id": plan["project_id"],
                              "distinct_time_ranges": plan["distinct_time_ranges"],
                              "content_review": plan["content_review"]}, ensure_ascii=False, indent=2))
        elif args.command == "render-batch":
            state = load_state(args.edit)
            clip_plan = Path(args.clips).resolve()
            require_in_edit(state, clip_plan)
            data = read_json(clip_plan)
            if not isinstance(data, dict) or data.get("project_id") != state["project"]["project_id"]:
                raise ValueError("高光清单未绑定本剧身份")
            validate_auto_plan(state, data, clip_plan)
            items = data.get("highlights", data.get("slots", []))
            validate_parallel_batch(state, items, Path(state["project"]["edit_dir"]) / "render")
            if args.checkpoint and not _inside(args.checkpoint, state["project"]["edit_dir"]):
                raise ValueError("断点文件必须位于本剧edit内")
            state["tracks"]["D_render"] = TRACK_RUNNING
            state.setdefault("gates", {}).pop("D_render", None)
            save_state(state)
            results, errors = render_highlight_batch(items, Path(state["project"]["edit_dir"]) / "render", args.workers, state)
            if args.checkpoint:
                with open(args.checkpoint, "w", encoding="utf-8") as f:
                    json.dump({"completed": [r["clip_id"] for r in results], "timestamp": time.time()}, f)
            state["artifacts"]["highlights_rendered"] = str(Path(args.edit) / "render")
            state["tracks"]["D_render"] = TRACK_BLOCKED if errors else TRACK_RUNNING
            state.setdefault("blockers", {})["D_render"] = "高光仅为中间产物，须完成200槽位拼接及门禁"
            save_state(state)
            print(json.dumps({"status": "highlights_ready" if not errors else "partial",
                              "completed": len(results), "errors": errors}, ensure_ascii=False, indent=2))
            if errors:
                return 1
        elif args.command == "concat-final":
            state = load_state(args.edit)
            results, errors = batch_concat_final(state, args.workers)
            save_state(state)
            print(json.dumps({"completed": len(results), "errors": errors}, ensure_ascii=False, indent=2))
            if errors:
                return 1
        elif args.command in ("finalize", "assemble"):
            state = load_state(args.edit)
            print(json.dumps(finalize_delivery(state, args.export, args.dry_run), ensure_ascii=False, indent=2))
        elif args.command == "audit":
            result = audit_clips(args.render_dir, args.count, not args.no_audio)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result["issues"]:
                return 1
        elif args.command == "deliver":
            delivered = deliver_clips(args.render_dir, args.export, args.dry_run)
            print(f"{'预览' if args.dry_run else '交付'}清单: {len(delivered)}条")
        return 0
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as e:
        print(f"阻断: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
