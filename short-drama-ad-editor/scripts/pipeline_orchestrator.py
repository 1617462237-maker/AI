#!/usr/bin/env python3
"""
短剧广告五轨并发管道编排器 (v2.3)
=====================================

以 v2.2 轻量五轨为绝对核心骨架（200高光必交 + 10封面可选），
只吸收 12.01 中「增强稳定、不新增门禁」的优点：

  - 状态原子写 + .bak 回退、单剧实例锁、媒体 .part 原子落盘
  - 子进程超时重试、worker 自适应、拼接侧车缓存、结构化日志
  - 多语言 CTA（29语种；外部口播优先/缺失自动TTS，绝不降级英语，库外语言待补译文）
  - 防串剧轻量指纹（警告 + 记录，不整批拒绝）

v2.3 稳定性加固（相对 v2.2.2）：
  - 全链路 CFR：渲染/拼接输出强制 -r 30，杜绝 concat 边界丢帧导致 29.90fps 误判。
  - 错误不吞：渲染/拼接每一条失败都写结构化日志并回传 detail，杜绝字符串错误盲区。
  - worker 收敛：parallel_items 统一 clamp 到 CPU 核数，供 batch_drama_runner 复用全局预算。
  - 多剧隔离：单剧 edit 独立、单剧锁、project_id 指纹，配合 batch_drama_runner 剧间子进程隔离。

不引入的门禁：210条强制封面、plan-auto 自动选段候选门禁、
逐词转写来源绑定、validate_batch_bindings 整批拒绝、shutil.rmtree 递归删除。

管道架构:
  TRACK A (主线)    : 1a→转写→1b→1c→1d→1e   [关键路径, 不可跳过]
  TRACK B (片尾母版) : CTA母版 | 暂停模板        [1a完成后启动, 与A并行]
  TRACK C (AI封面)   : 封面规格 (可选)          [零依赖, 立即启动]
  TRACK D (渲染拼接) : 1f→定格尾→拼接200条      [1e完成后启动]
  TRACK E (审计交付) : 审计→SHA256→复制        [D完成后启动]

用法:
  python pipeline_orchestrator.py init --source "C:/path/to/drama" \
      --output "C:/path/to/export" --date 2026.12.01 --abbr SYY
  python pipeline_orchestrator.py status --edit "C:/path/to/drama/edit"
  python pipeline_orchestrator.py launch-background --edit "C:/path/to/drama/edit"
  python pipeline_orchestrator.py render-batch --edit "C:/path/to/drama/edit" \
      --clips ranked_slots.json --workers 8
  python pipeline_orchestrator.py make-freeze-tails --edit "C:/path/to/drama/edit" --workers 8
  python pipeline_orchestrator.py concat-final --edit "C:/path/to/drama/edit" --workers 8
  python pipeline_orchestrator.py audit --render-dir "C:/path/to/drama/edit/render/final" --count 200
  python pipeline_orchestrator.py deliver --render-dir "C:/path/to/drama/edit/render/final" \
      --export "C:/path/to/export/drama-导出"
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional

SCRIPT_DIR = Path(__file__).parent
STATE_FILE_NAME = "pipeline_state.json"
LOCK_FILE_NAME = ".pipeline.lock"

_log_lock = threading.Lock()

# 轨道状态
TRACK_PENDING = "pending"
TRACK_RUNNING = "running"
TRACK_DONE = "done"
TRACK_FAILED = "failed"
TRACK_SKIPPED = "skipped"

# 轨道定义
TRACKS = {
    "A_analysis":    "素材分析与排名",
    "B_masters":     "片尾母版预生成",
    "C_covers":      "AI封面视频",
    "D_render":      "渲染与拼接",
    "E_deliver":     "审计与交付",
}

# 类型与命名
STYLE_NAMES = {"dynamic": "动态片尾类型", "pause": "暂停键类型", "spinner": "旋转加载圈类型"}
NAME_PATTERN = re.compile(r"^(.+)-(\d{4}\.\d{2}\.\d{2})-(动态片尾类型|暂停键类型|旋转加载圈类型|10秒封面素材)-(.+)-(\d{3})\.mp4$")

# 高光时长硬边界（共用同一容差，避免 3.0 秒被浮点压到 2.99999 误判）
MIN_HIGHLIGHT_SECS = 3.0
MAX_HIGHLIGHT_SECS = 8.0
DUR_EPS = 1e-6
FREEZE_TAIL_SECS = 5.0


# ── 基础工具 ──────────────────────────────────────────────────────────────

def ffmpeg():
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe():
    return shutil.which("ffprobe") or "ffprobe"


def run_quiet(cmd, timeout=600, retries=2):
    """执行子进程；仅超时自动重试，非零返回码视为真实错误不重试。"""
    last = None
    for attempt in range(retries + 1):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout)
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as exc:
            last = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    return 1, "", f"命令超时（已重试{retries}次）: {last}"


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


# ── 稳定性地基：原子写 / 锁 / 日志 ─────────────────────────────────────────

def read_json(path):
    """读 JSON，损坏时回退同名 .bak，仍失败才报错，绝不返回半截数据。"""
    path = Path(path)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        bak = path.with_name(path.name + ".bak")
        if bak.exists():
            try:
                with open(bak, encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        raise ValueError(f"JSON 读取失败且无可用备份: {path} ({exc})") from exc


def _safe_unlink(path):
    """逐文件清理，绝不递归删除。"""
    try:
        Path(path).unlink()
    except (FileNotFoundError, OSError):
        pass


def _atomic_write_text(target, text):
    """原子写：tmp + fsync + os.replace，崩溃不会损坏目标。"""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)


def _atomic_write_json(target, data):
    _atomic_write_text(target, json.dumps(data, ensure_ascii=False, indent=2))


def _inside(path, parent):
    path, parent = Path(path).resolve(), Path(parent).resolve()
    return path == parent or parent in path.parents


def _pid_alive(pid):
    if pid is None:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def acquire_project_lock(edit_dir):
    """单剧实例锁；检测到残留死锁才清理，否则提示已有实例占用。"""
    lock = Path(edit_dir) / LOCK_FILE_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.time()}\n".encode("utf-8"))
            os.close(fd)
            return lock
        except FileExistsError:
            pid = None
            try:
                pid = int(lock.read_text(encoding="utf-8").split()[0])
            except (ValueError, IndexError, OSError):
                pass
            if pid is not None and not _pid_alive(pid):
                _safe_unlink(lock)
                continue
            raise ValueError(f"本剧管道已被另一实例锁定: {lock}")
    raise ValueError(f"本剧管道锁定冲突: {lock}")


def release_project_lock(lock):
    if lock:
        _safe_unlink(lock)


def log_event(edit_dir, event, level="info", **fields):
    """追加一行结构化 JSON 日志；失败不影响主流程。"""
    try:
        entry = {"ts": datetime.now().isoformat(), "level": level, "event": event}
        entry.update(fields)
        line = json.dumps(entry, ensure_ascii=False)
        log_path = Path(edit_dir) / "logs" / "pipeline.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with _log_lock:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass


def project_identity(source):
    return hashlib.sha256(str(Path(source).resolve()).casefold().encode("utf-8")).hexdigest()


# ── 防串剧轻量指纹（警告不阻断）────────────────────────────────────────────

def check_source_fingerprints(state):
    """逐剧核对源集合与 SHA256；返回警告列表并记日志，不整批拒绝。"""
    project = state["project"]
    source = Path(project["source_dir"]).resolve()
    warnings = []
    if project.get("project_id") != project_identity(source):
        warnings.append(f"project_id 与素材目录不符（旧状态未迁移）: {project.get('project_id')}")
    sources = state.get("sources")
    if isinstance(sources, list) and sources:
        current = {p.name: p for p in source.iterdir() if p.is_file() and
                   p.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}}
        if set(current) != {r.get("name") for r in sources}:
            warnings.append("源素材集合与初始化清单不同")
        for record in sources:
            path = Path(record["path"]).resolve()
            if path.name not in current or path != current[path.name].resolve():
                warnings.append(f"源素材路径串剧或不在本剧顶层: {path.name}")
                continue
            if record.get("sha256") and sha256_file(path) != record["sha256"]:
                warnings.append(f"源素材内容变化: {path.name}")
    if warnings:
        log_event(project["edit_dir"], "source_fingerprint_warning", level="warn", warnings=warnings)
    return warnings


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


def worker_budget(requested):
    """返回受 CPU 核数约束的 worker 数（全局预算上限，供多剧并行划分复用）。"""
    try:
        return max(1, min(int(requested), os.cpu_count() or 1))
    except (TypeError, ValueError):
        return 1


def parallel_items(items, callback, workers):
    """worker 自适应并发：收敛到 min(workers, CPU核数)。"""
    workers = worker_budget(workers)
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(callback, item): item for item in items}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as e:
                errors.append({"item": futures[future], "error": str(e)})
    return results, errors


# ── 多语言 CTA（外部口播优先 / 缺失自动TTS，绝不降级英语）──────────────────

def resolve_cta(state):
    """解析 CTA 语种与口播来源。

    - 库外语言 → voice_status=pending_translation（待补译文），暂停该剧，不降级英语。
    - 外部 --voiceover 优先（历史为激昂男声，用于男声母版）。
    - 缺失时男/女均走自动 ElevenLabs TTS。
    """
    from cta_localization import build_cta_config, validate_voiceover
    project = state["project"]
    cta = state.get("cta")
    if not cta:
        cta = build_cta_config(project["source_dir"], explicit=project.get("language"))
        state["cta"] = cta

    if cta.get("pending"):
        cta["voice_status"] = "pending_translation"
        cta["pending_reason"] = cta.get("pending_reason") or "库外语言待补译文"
        log_event(project["edit_dir"], "cta_pending_translation", level="warn",
                  reason=cta["pending_reason"])
        return cta

    # 外部口播优先：文件存在且语种匹配时，用作男声母版
    ok, reason = validate_voiceover(cta, state.get("voiceover_path"), state.get("voiceover_language"))
    if ok:
        cta["voice_status"] = "ready"
        cta["external_voice_gender"] = "male"
    else:
        cta["voice_status"] = "pending"
        cta["voice_source_note"] = reason
        log_event(project["edit_dir"], "cta_voice_auto_tts", level="info",
                  language=cta["language"], reason=reason)
    return cta


# ── 内容质量门禁（保留的、有价值的）────────────────────────────────────────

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
    """输出低分辨率帧哈希，拒绝静态黑底或伪造静态旋转尾。"""
    rc, out, _ = run_quiet([
        ffmpeg(), "-v", "error", "-i", str(path), "-an", "-vf", "fps=6,scale=64:114",
        "-f", "framemd5", "-",
    ])
    hashes = {line.rsplit(",", 1)[-1].strip() for line in out.splitlines()
              if line.strip() and not line.startswith("#")}
    return rc == 0 and len(hashes) > 1


# ── 配置管理 ──────────────────────────────────────────────────────────────

def init_config(source_dir, output_dir, date_str, abbr="SYY",
                voiceover_path=None, workers=8, language=None, voiceover_language=None,
                no_tts=False):
    """生成项目配置 pipeline_state.json（含 project_id 与源 SHA 指纹）。"""
    source = Path(source_dir).resolve()
    output = Path(output_dir).resolve()
    edit = source / "edit"
    export = output / f"{source.name}-导出"

    if not source.exists():
        print(f"❌ 源文件夹不存在: {source}")
        sys.exit(1)

    video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
    videos = sorted([
        f for f in source.iterdir()
        if f.suffix.lower() in video_exts and f.is_file()
        and "edit" not in f.parts and "导出" not in f.name
    ])
    if not videos:
        print(f"❌ 源文件夹内未找到视频文件: {source}")
        sys.exit(1)

    config = {
        "version": "2.3",
        "created_at": datetime.now().isoformat(),
        "project": {
            "drama_name": source.name,
            "source_dir": str(source),
            "output_dir": str(output),
            "edit_dir": str(edit),
            "export_dir": str(export),
            "date": date_str,
            "abbr": abbr,
            "workers": workers,
            "project_id": project_identity(source),
            "language": language,
            "no_tts": no_tts,
        },
        "voiceover_path": voiceover_path,
        "voiceover_language": voiceover_language,
        "sources": [],
        "tracks": {t: TRACK_PENDING for t in TRACKS},
        "artifacts": {
            "transcriptions": None, "story_summary": None, "genre_diagnosis": None,
            "highlights_json": None, "ranked_slots": None, "cta_master": None,
            "pause_overlay": None, "spinner_overlay": None, "cover_spec": None,
            "cover_videos": [], "highlights_rendered": None, "final_200": None,
            "final_210": None,
        },
        "stats": {
            "source_count": len(videos), "total_duration_sec": 0,
            "target_clips": 200, "target_total": 210,
        },
        "fingerprint_warnings": [],
    }

    for v in videos:
        info = probe_video(v)
        if info:
            config["sources"].append({
                "path": str(v), "name": v.name, "width": info["width"],
                "height": info["height"], "fps": info["fps"],
                "duration": info["duration"], "codec": info["codec"],
                "sha256": sha256_file(v),
            })
            config["stats"]["total_duration_sec"] += info["duration"]
        else:
            config["sources"].append({"path": str(v), "name": v.name, "error": "无法探测"})

    edit.mkdir(parents=True, exist_ok=True)
    state_path = edit / STATE_FILE_NAME
    _atomic_write_json(state_path, config)

    print(f"✅ 管道配置已生成: {state_path}")
    print(f"   剧名: {source.name}")
    print(f"   源视频: {len(videos)} 集, 总时长 {config['stats']['total_duration_sec']:.0f} 秒")
    print(f"   导出目录: {export}")
    print(f"\n📋 下一步: python pipeline_orchestrator.py status")
    return config


def load_state(edit_dir):
    state_path = Path(edit_dir) / STATE_FILE_NAME
    if not state_path.exists():
        print(f"❌ 状态文件不存在: {state_path}")
        print(f"   请先运行: python pipeline_orchestrator.py init --source ... --output ...")
        sys.exit(1)
    return read_json(state_path)


def save_state(state):
    """原子写状态；替换前把上一份合法 JSON 存为 .bak。"""
    state_path = Path(state["project"]["edit_dir"]) / STATE_FILE_NAME
    state["updated_at"] = datetime.now().isoformat()
    if state_path.exists():
        try:
            shutil.copy2(state_path, state_path.with_name(state_path.name + ".bak"))
        except OSError:
            pass
    _atomic_write_json(state_path, state)


# ── 状态查询 ──────────────────────────────────────────────────────────────

def print_status(edit_dir):
    s = load_state(edit_dir)
    p = s["project"]

    print("=" * 62)
    print(f"  管道状态 (v2.3): {p['drama_name']}")
    print(f"  日期: {p['date']}  |  缩写: {p['abbr']}  |  并发: {p['workers']} workers")
    print("=" * 62)

    src_ok = sum(1 for v in s["sources"] if "error" not in v)
    src_err = len(s["sources"]) - src_ok
    print(f"\n  📁 源素材: {len(s['sources'])} 集 ({src_ok} 正常"
          + (f", {src_err} 异常" if src_err else "") + ")")

    icons = {TRACK_PENDING: "⏳", TRACK_RUNNING: "🔄", TRACK_DONE: "✅",
             TRACK_FAILED: "❌", TRACK_SKIPPED: "⏭️"}
    print(f"\n  📊 轨道状态:")
    for tid, label in TRACKS.items():
        status = s["tracks"].get(tid, TRACK_PENDING)
        print(f"     {icons.get(status, '❓')} 轨道 {tid[0]}: {label} [{status}]")

    cta = s.get("cta") or {}
    if cta:
        lang = cta.get("language") or "待补译文"
        loc = cta.get("locale") or "-"
        print(f"\n  🌐 CTA: {lang} / {loc} (voice={cta.get('voice_status')})")
        reason = cta.get("pending_reason") or cta.get("degraded_reason") or cta.get("voice_source_note")
        if reason:
            print(f"     ⚠️ {reason}")

    if s.get("fingerprint_warnings"):
        print(f"\n  ⚠️ 指纹警告:")
        for w in s["fingerprint_warnings"]:
            print(f"     - {w}")

    print(f"\n  📦 关键产物:")
    for key, label in [
        ("story_summary", "1b 剧情总览"),
        ("genre_diagnosis", "1c 题材诊断"),
        ("highlights_json", "1d 高光候选"),
        ("ranked_slots", "1e 排名槽位"),
        ("cta_master", "CTA动态母版"),
        ("cover_videos", "AI封面视频(可选)"),
        ("highlights_rendered", "高光渲染"),
        ("final_200", "200条成片"),
        ("final_210", "210条总交付"),
    ]:
        val = s["artifacts"].get(key)
        if isinstance(val, list):
            done = len(val)
            target = 10 if key == "cover_videos" else 200
            bar = "█" * (done * 10 // max(1, target)) + "░" * (10 - done * 10 // max(1, target))
            print(f"     [{bar}] {label}: {done}/{target}")
        elif isinstance(val, dict):
            parts = [f"{g}={Path(str(v)).name}" for g, v in val.items() if v]
            print(f"     ✅ {label}: " + ", ".join(parts))
        elif val and Path(str(val)).exists():
            print(f"     ✅ {label}: {val}")
        else:
            print(f"     ⬜ {label}: 未生成")

    print(f"\n  💡 下一步:")
    pending_tracks = [tid for tid, st in s["tracks"].items() if st == TRACK_PENDING]
    if "A_analysis" in pending_tracks:
        print(f"     → 开始在对话中执行轨道A: 1a素材清点→转写→1b剧情总览")
    elif "B_masters" in pending_tracks or "C_covers" in pending_tracks:
        print(f"     → 启动并行轨道B+C: launch-background")
    elif "D_render" in pending_tracks:
        print(f"     → 开始轨道D渲染: render-batch → make-freeze-tails → concat-final")
    elif "E_deliver" in pending_tracks:
        print(f"     → 开始轨道E审计交付: audit → deliver")
    else:
        print(f"     🎉 全管道已完成!")
    print()


# ── 轨道B: 片尾母版预生成 ─────────────────────────────────────────────────

def _resolve_voice_for_gender(state, cta, gender):
    """返回 (voice_path, voice_duration)。外部口播优先(男)，缺失自动 ElevenLabs TTS。"""
    from tts_voiceover import ensure_voiceover
    p = state["project"]
    if gender == "male" and cta.get("external_voice_gender") == "male":
        ext = state.get("voiceover_path")
        if ext and Path(str(ext)).is_file():
            return str(Path(ext).resolve()), probe_audio_duration(ext)
    if p.get("no_tts"):
        raise ValueError(f"缺{gender}口播且已禁用自动TTS(--no-tts)")
    cache_dir = Path(p["edit_dir"]) / "voice_cache"
    path, duration = ensure_voiceover(cta, gender, cache_dir, api_key=None)
    if not path:
        raise ValueError(f"{gender}口播缺失且自动TTS失败: {duration}")
    return path, duration


def _build_cta_master(state, cta, gender, voice_path, voice_duration, bg_path):
    """为单个 gender 生成 CTA 母版并缓存；返回产物路径。"""
    from cta_localization import cta_video_filter
    p = state["project"]
    edit = Path(p["edit_dir"])
    duration = math.ceil(max(5.0, 0.5 + voice_duration) * 30) / 30
    if duration > 12:
        raise ValueError(f"{gender}口播过长，无法为至少3秒高光保留15秒总长预算")
    voice = Path(voice_path).resolve()
    skip_keys = ("voice_status", "degraded_reason", "external_voice_gender", "voice_source_note", "tts")
    key_data = {"cta": {k: v for k, v in cta.items() if k not in skip_keys},
                "gender": gender, "voice_path": str(voice), "voice_sha256": sha256_file(voice),
                "voice_language": cta["language"],
                "background": str(bg_path.resolve()), "background_sha256": sha256_file(bg_path),
                "duration": duration, "version": "2.2.2"}
    cache_key = hashlib.sha256(json.dumps(key_data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    out_dir = edit / "cta_master_pregen" / cta["locale"] / gender
    out_file = out_dir / f"CTA_{cache_key}.mp4"

    if out_file.exists():
        _, errors = validate_video(out_file)
        if not errors:
            print(f"   ♻️ 复用{gender} CTA母版: {out_file.name}")
            return str(out_file)
        _safe_unlink(out_file)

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
    part = out_file.with_name(out_file.name + ".part")
    _safe_unlink(part)
    rc, _, err = run_quiet([
        ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-stream_loop", "-1", "-i", str(bg_path),
        "-i", str(voice), "-filter_complex", filters, "-map", "[v]", "-map", "[a]",
        "-t", str(duration), "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p", "-f", "mp4", str(part),
    ])
    _, errors = validate_video(part) if rc == 0 else (None, [err[-300:]])
    if errors:
        _safe_unlink(part)
        raise ValueError(f"{gender} CTA母版生成或验收失败: {errors}")
    os.replace(part, out_file)
    print(f"   ✅ {gender} CTA母版预生成完成: {out_file}")
    return str(out_file)


def launch_cta_master(state):
    """生成男/女双 CTA 母版（真实动态背景 + 目标语言口播；外部口播优先，缺失自动 TTS）。"""
    cta = resolve_cta(state)
    p = state["project"]

    if cta.get("pending"):
        save_state(state)
        raise ValueError(f"CTA待补译文，暂停本剧（不降级英语）: {cta.get('pending_reason')}")

    background = state["artifacts"].get("cta_background")
    if not background:
        # v2.2 兜底：用源片首集作为真实动态背景
        sources = [s for s in state["sources"] if "error" not in s]
        if not sources:
            print("⚠️  无可用动态背景，跳过CTA母版预生成")
            return False
        background = sources[0]["path"]
    if isinstance(background, dict) and background.get("contains_cta") is True:
        raise ValueError("CTA背景已含CTA，禁止重复叠加")
    bg_path = artifact_path(state, background)
    _, issues = validate_video(bg_path, check_audio=True, max_duration=float("inf"), check_format=False)
    if issues or not has_motion(bg_path):
        raise ValueError(f"CTA背景不是验收合格的有音轨动态视频: {issues}")

    masters = {}
    for gender in cta.get("genders", ["male", "female"]):
        voice_path, voice_duration = _resolve_voice_for_gender(state, cta, gender)
        masters[gender] = _build_cta_master(state, cta, gender, voice_path, voice_duration, bg_path)

    state["artifacts"]["cta_master"] = masters
    save_state(state)
    return True


def launch_pause_templates(state):
    """登记已有暂停/旋转图标；图标不等于已验收片尾。"""
    p = state["project"]
    edit = Path(p["edit_dir"])
    tmpl_dir = edit / "overlay_templates"
    tmpl_dir.mkdir(parents=True, exist_ok=True)

    results = {}
    pause_png = tmpl_dir / "pause_icon.png"
    if not pause_png.exists():
        rc, _, err = run_quiet([
            ffmpeg(), "-y", "-f", "lavfi", "-i", "color=c=white@0.0:s=720x1280:d=1:r=1",
            "-vf", "drawbox=x=320:y=560:w=30:h=90:color=white@0.8:t=fill,"
                   "drawbox=x=370:y=560:w=30:h=90:color=white@0.8:t=fill",
            "-vframes", "1", str(pause_png),
        ])
        if rc == 0:
            results["pause_overlay"] = str(pause_png)
    else:
        results["pause_overlay"] = str(pause_png)

    spinner_dir = tmpl_dir / "spinner_frames"
    spinner_dir.mkdir(parents=True, exist_ok=True)
    existing = list(spinner_dir.glob("*.png"))
    if len(existing) < 4:
        for i in range(4):
            out_frame = spinner_dir / f"spinner_{i:02d}.png"
            run_quiet([
                ffmpeg(), "-y", "-f", "lavfi", "-i", "color=c=white@0.0:s=720x1280:d=1:r=1",
                "-vf", f"drawtext=text='◌':fontsize=48:fontcolor=white@0.8:"
                       f"x=(w-text_w)/2:y=(h-text_h)/2:fontfile=/Windows/Fonts/segoeui.ttf",
                "-vframes", "1", str(out_frame),
            ])
    results["spinner_overlay"] = str(spinner_dir)

    state["artifacts"]["pause_overlay"] = results.get("pause_overlay")
    state["artifacts"]["spinner_overlay"] = results.get("spinner_overlay")
    save_state(state)
    return len(results) > 0


def _freeze_ui_assets():
    candidates = [
        Path(os.path.expanduser("~/.workbuddy/skills/short-video-freeze-ui/assets")),
        SCRIPT_DIR.parent.parent / "short-video-freeze-ui" / "assets",
    ]
    for base in candidates:
        pause = base / "ui_pause.png"
        spinner = base / "ui_spinner.png"
        if pause.exists() and spinner.exists():
            return str(pause), str(spinner)
    raise ValueError("缺少 short-video-freeze-ui 的 ui_pause.png / ui_spinner.png 图标资产")


# ── 定格尾（暂停键 / 旋转圈，静音无 CTA）─────────────────────────────────

def make_freeze_tail(state, highlight_path, style, out_path, frame_dir):
    """从高光末帧提取静止画面，叠加暂停键/旋转圈，生成5秒静音定格尾（.part+原子改名）。

    不创建临时目录、不递归删除：末帧写入共享 frame_dir 唯一文件并用 -y 覆盖，幂等缓存。
    """
    if style not in ("pause", "spinner"):
        raise ValueError("定格尾样式只能是 pause 或 spinner")
    pause_icon, spinner_icon = _freeze_ui_assets()
    icon = pause_icon if style == "pause" else spinner_icon
    frame = Path(frame_dir) / f"{Path(out_path).stem}_lastframe.png"
    if not frame.exists():
        rc, _, err = run_quiet([
            ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-sseof", "-0.1",
            "-i", str(highlight_path), "-frames:v", "1", "-q:v", "2", str(frame),
        ])
        if rc or not frame.exists():
            raise ValueError(f"末帧提取失败: {err[-200:]}")
    if style == "spinner":
        icon_chain = "[1:v]fps=30,format=rgba,rotate=a=2*PI*1.15*t:ow=132:oh=132:c=none[icon]"
    else:
        icon_chain = "[1:v]fps=30,format=rgba[icon]"
    filters = (
        "[0:v]fps=30,format=yuv420p,"
        "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.25:t=fill[bg];"
        f"{icon_chain};"
        "[bg][icon]overlay=(W-w)/2:(H-h)/2:format=auto,format=yuv420p[v]"
    )
    part = Path(out_path).with_name(Path(out_path).name + ".part")
    _safe_unlink(part)
    rc, _, err = run_quiet([
        ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-i", str(frame), "-loop", "1", "-i", icon,
        "-filter_complex", filters, "-map", "[v]", "-t", str(FREEZE_TAIL_SECS),
        "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(part),
    ])
    _, errors = validate_video(part, check_audio=False) if rc == 0 else (None, [err[-200:]])
    if errors:
        _safe_unlink(part)
        raise ValueError(f"定格尾验收失败: {errors}")
    os.replace(part, out_path)
    return out_path


def make_freeze_tails(state, workers=8):
    """为每个暂停/旋转槽位生成静音定格尾；spinner 必须有真实旋转。"""
    slots = load_ranked_slots(state)
    freeze_slots = [s for s in slots if s["style"] in ("pause", "spinner")]
    if len(freeze_slots) != 100:
        raise ValueError(f"暂停/旋转槽位应恰好100个，实际{len(freeze_slots)}")
    rendered = state["artifacts"].get("highlights_rendered")
    render_dir = artifact_path(state, rendered) if rendered else Path(state["project"]["edit_dir"]) / "render"
    if not Path(render_dir).is_dir():
        raise ValueError("缺少已渲染高光目录，无法制作定格尾")
    out_dir = Path(state["project"]["edit_dir"]) / "freeze_tails"
    out_dir.mkdir(parents=True, exist_ok=True)
    frame_dir = Path(state["project"]["edit_dir"]) / "freeze_frames"
    frame_dir.mkdir(parents=True, exist_ok=True)

    def render_one(slot):
        clip_id = slot.get("clip_id") or slot.get("highlight_id") or slot.get("master")
        if not clip_id or Path(str(clip_id)).name != str(clip_id):
            raise ValueError(f"槽位{slot['index']}缺少安全高光引用")
        highlight = Path(render_dir) / f"{clip_id}.mp4"
        if not highlight.exists():
            raise ValueError(f"槽位{slot['index']}缺少已渲染高光: {highlight.name}")
        style = slot["style"]
        out = out_dir / f"{style}_{clip_id}.mp4"
        if out.exists():
            _, errors = validate_video(out, check_audio=False)
            if errors or (style == "spinner" and not has_motion(out)):
                _safe_unlink(out)
        if not out.exists():
            make_freeze_tail(state, highlight, style, out, frame_dir)
        if style == "spinner" and not has_motion(out):
            _safe_unlink(out)
            raise ValueError(f"槽位{slot['index']}旋转圈尾无真实旋转")
        return slot["index"], str(out)

    results, errors = parallel_items(freeze_slots, render_one, workers)
    tails = {str(index): path for index, path in results}
    state["artifacts"]["freeze_tails_by_slot"] = tails
    save_state(state)
    return results, errors


# ── 轨道C: AI封面（可选）──────────────────────────────────────────────────

def launch_cover_spec(state):
    """生成封面视频参数规格（10组，可选；不纳入200必交门禁）。"""
    p = state["project"]
    edit = Path(p["edit_dir"])
    spec_path = edit / "cover_video_spec.json"
    if spec_path.exists():
        print(f"   封面规格已存在: {spec_path}")
        state["artifacts"]["cover_spec"] = str(spec_path)
        save_state(state)
        return str(spec_path)

    gen_script = SCRIPT_DIR / "generate_cover_videos.py"
    if not gen_script.exists():
        print("   ⚠️ generate_cover_videos.py 不存在, 跳过")
        return None
    rc, out, err = run_quiet([
        sys.executable, str(gen_script), "spec",
        "--drama", p["drama_name"],
        "--output", str(spec_path),
    ])
    if rc == 0:
        state["artifacts"]["cover_spec"] = str(spec_path)
        save_state(state)
        print(f"   ✅ 封面规格: {spec_path}")
        return str(spec_path)
    print(f"   ❌ 生成失败: {err[-300:]}")
    return None


# ── 轨道D: 并行渲染 ──────────────────────────────────────────────────────

def render_highlight_batch(items, output_dir, workers=8, state=None):
    """并行渲染一批高光片段（时长3~8秒硬边界 + .part原子落盘）。"""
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
        if not MIN_HIGHLIGHT_SECS - DUR_EPS <= duration < MAX_HIGHLIGHT_SECS:
            raise ValueError("高光时长必须至少3秒且严格小于8秒")
        if dst.exists():
            _, errors = validate_video(dst)
            if not errors:
                return {"clip_id": item["clip_id"], "path": str(dst), "status": "cached"}
            _safe_unlink(dst)
        part = dst.with_name(dst.name + ".part")
        _safe_unlink(part)
        rc, _, err = run_quiet([
            ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-ss", str(item["start"]),
            "-i", str(item["source"]), "-t", str(duration), "-map", "0:v:0", "-map", "0:a:0",
            "-vf", "fps=30,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac",
            "-ar", "44100", "-ac", "2", "-b:a", "128k", "-r", "30", "-movflags", "+faststart", "-f", "mp4", str(part),
        ])
        _, errors = validate_video(part) if rc == 0 else (None, [err[-200:]])
        if errors:
            _safe_unlink(part)
            raise ValueError(str(errors))
        os.replace(part, dst)
        return {"clip_id": item["clip_id"], "path": str(dst), "status": "rendered"}

    results, errors = parallel_items(list(unique.values()), render_one, workers)
    # 错误不吞：每一条失败都写结构化日志，避免字符串错误形成盲区。
    if errors and state is not None:
        edit_dir = state.get("project", {}).get("edit_dir")
        if edit_dir:
            for e in errors:
                clip_id = (e.get("item") or {}).get("clip_id", "?")
                log_event(edit_dir, "render_highlight_failed", level="error",
                          clip_id=clip_id, error=str(e.get("error")))
    return results, errors


def standard_name(state, index, style):
    """生成标准交付文件名，并校验其构成安全。"""
    p = state["project"]
    label = "10秒封面素材" if style == "cover" else STYLE_NAMES[style]
    name = f"{p['drama_name']}-{p['date']}-{label}-{p['abbr']}-{index:03d}.mp4"
    if Path(name).name != name or not NAME_PATTERN.fullmatch(name):
        raise ValueError("剧名、日期或缩写不能构成安全的标准交付文件名")
    return name


def load_ranked_slots(state):
    """加载排名槽位（轻量，不绑定转写来源；仅校验结构与数量）。"""
    value = state["artifacts"].get("ranked_slots")
    data = value if isinstance(value, (list, dict)) else read_json(require_in_edit(state, artifact_path(state, value)))
    if not isinstance(data, dict):
        raise ValueError("ranked_slots 必须是含 slots 的对象")
    slots = data.get("slots", data.get("ranked_slots"))
    if not isinstance(slots, list) or len(slots) != 200:
        raise ValueError("ranked_slots必须明确列出200个槽位")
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

    # 男女分配：动态槽位按 index 升序，前 50 男 / 后 50 女；
    # 若奇数多出归男；男女都必须出现（n>=2 时强制各至少 1 条）。
    dynamic = sorted([s for s in normalized if s["style"] == "dynamic"], key=lambda s: s["index"])
    n = len(dynamic)
    male_count = (n + 1) // 2
    for i, s in enumerate(dynamic):
        s["gender"] = "male" if i < male_count else "female"
    if n >= 2:
        if not any(s["gender"] == "female" for s in dynamic):
            dynamic[-1]["gender"] = "female"
        if not any(s["gender"] == "male" for s in dynamic):
            dynamic[0]["gender"] = "male"

    return sorted(normalized, key=lambda s: s["index"])


def slot_inputs(state, slot):
    """解析单个槽位的高光与片尾路径（轻量，不做哈希/语言元数据绑定）。"""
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
        cta_master = artifacts.get("cta_master")
        if isinstance(cta_master, dict):
            gender = slot.get("gender", "male")
            tail_value = cta_master.get(gender) or cta_master.get("male") or cta_master.get("female")
        else:
            tail_value = cta_master
    else:
        tail_value = artifacts.get("freeze_tails_by_slot", {}).get(str(slot["index"]))
    if not tail_value:
        raise ValueError(f"槽位{slot['index']}缺少{style}片尾（dynamic=CTA母版 / pause·spinner=定格尾）")
    tail = require_in_edit(state, artifact_path(state, tail_value))

    h_info, errors = validate_video(highlight)
    t_info, tail_errors = validate_video(tail, check_audio=(style == "dynamic"))
    if errors or tail_errors:
        raise ValueError(f"槽位{slot['index']}输入验收失败: {errors + tail_errors}")
    if not MIN_HIGHLIGHT_SECS - DUR_EPS <= h_info["duration"] < MAX_HIGHLIGHT_SECS:
        raise ValueError(f"槽位{slot['index']}高光须至少3秒且严格小于8秒")
    if h_info["duration"] + t_info["duration"] > 15.001:
        raise ValueError(f"槽位{slot['index']}高光加片尾超过15秒，禁止截断口播")
    if style == "spinner" and not has_motion(tail):
        raise ValueError(f"槽位{slot['index']}旋转圈尾没有真实旋转")
    return highlight, tail


def concat_final_clip(highlight_path, cta_path, output_path):
    """高光 + 片尾拼接为一条成片（.part+原子改名，禁止自动覆盖）。"""
    h_info, t_info = probe_video(highlight_path), probe_video(cta_path)
    if not h_info or not t_info or not h_info["has_audio"]:
        return False, "高光或片尾不可读，或原高光缺少音轨"
    if h_info["duration"] + t_info["duration"] > 15.001:
        return False, "高光与片尾合计超过15秒"
    if Path(output_path).exists():
        return False, "目标已存在，禁止自动覆盖"
    part = Path(str(output_path) + ".part")
    _safe_unlink(part)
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
        "-b:a", "128k", "-r", "30", "-movflags", "+faststart", "-f", "mp4", str(part),
    ])
    if rc != 0:
        _safe_unlink(part)
        return False, err[-200:]
    _, errors = validate_video(part)
    if errors:
        _safe_unlink(part)
        return False, f"拼接验收失败: {errors}"
    os.replace(part, output_path)
    return True, None


def batch_concat_final(state, workers=4):
    """按200个排名槽位拼接；预检查全部片尾后才开始渲染。"""
    try:
        slots = load_ranked_slots(state)
        inputs = {s["index"]: slot_inputs(state, s) for s in slots}
    except (ValueError, OSError, KeyError) as e:
        state["tracks"]["D_render"] = TRACK_FAILED
        save_state(state)
        return [], [{"error": str(e)}]

    final_dir = Path(state["project"]["edit_dir"]) / "render" / "final"
    final_dir.mkdir(parents=True, exist_ok=True)

    def concat_one(slot):
        index = slot["index"]
        highlight, tail = inputs[index]
        out = final_dir / standard_name(state, index, slot["style"])
        key = hashlib.sha256((sha256_file(highlight) + sha256_file(tail)).encode()).hexdigest()
        cached = state.setdefault("concat_cache", {}).get(str(index), {})
        sidecar = out.with_name(out.name + ".concat.json")
        if sidecar.exists() and not cached:
            try:
                cached = read_json(sidecar)
            except ValueError:
                cached = {}
        if out.exists():
            if cached.get("input_key") != key:
                raise ValueError(f"已有成片缺少匹配缓存，禁止覆盖: {out}")
            status = "cached"
        else:
            ok, err = concat_final_clip(highlight, tail, out)
            if not ok:
                raise ValueError(err)
            status = "concat"
        _, errors = validate_video(out)
        if errors:
            raise ValueError(f"成片验收失败: {out.name}: {errors}")
        result = {"slot_id": index, "style": slot["style"], "output": str(out),
                  "status": status, "input_key": key}
        _atomic_write_json(sidecar, {"input_key": key})
        return result

    results, errors = parallel_items(slots, concat_one, workers)
    for result in results:
        state.setdefault("concat_cache", {})[str(result["slot_id"])] = result
    # 错误不吞：拼接失败逐条写结构化日志（时长越界/缺高光/帧率异常等真实原因）。
    if errors:
        for e in errors:
            slot_id = (e.get("item") or {}).get("index", "?")
            log_event(state["project"]["edit_dir"], "concat_final_failed", level="error",
                      slot_id=slot_id, error=str(e.get("error")))
    if len(results) == 200 and not errors:
        audit = audit_clips(final_dir, 200)
        if audit["issues"]:
            errors.append({"error": audit["issues"]})
        else:
            state["artifacts"]["final_200"] = str(final_dir)
    state["tracks"]["D_render"] = TRACK_DONE if (len(results) == 200 and not errors) else TRACK_FAILED
    save_state(state)
    return results, errors


# ── 轨道E: 审计与交付 ────────────────────────────────────────────────────

def audit_clips(render_dir, expected_count=200):
    """审计渲染目录中的所有视频：命名、规格、数量与类型分布。"""
    render_dir = Path(render_dir)
    clips = sorted(render_dir.glob("*.mp4"))
    issues = []
    passed = 0
    distribution = {"dynamic": 0, "pause": 0, "spinner": 0, "cover": 0}
    indices = []
    name_groups = set()

    if len(clips) != expected_count:
        issues.append(f"数量不匹配: 期望{expected_count}, 实际{len(clips)}")

    for clip in clips:
        item_issues = []
        match = NAME_PATTERN.fullmatch(clip.name)
        cover = False
        if not match:
            item_issues.append("命名不符合交付标准")
        else:
            title, date, label, abbr, number = match.groups()
            idx = int(number)
            indices.append(idx)
            name_groups.add((title, date, abbr))
            cover = label == "10秒封面素材"
            style = "cover" if cover else next((k for k, v in STYLE_NAMES.items() if v == label), None)
            if style:
                distribution[style] += 1
            if cover and not 201 <= idx <= 210:
                item_issues.append("封面序号越界")
            if not cover and not 1 <= idx <= 200:
                item_issues.append("序号越界")
        try:
            _, errs = validate_video(clip, check_audio=True, cover=cover)
            item_issues.extend(errs)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            item_issues.append(f"验收异常: {e}")
        if item_issues:
            issues.append(f"{clip.name}: {'; '.join(item_issues)}")
        else:
            passed += 1

    if indices and sorted(indices) != list(range(1, expected_count + 1)):
        issues.append(f"序号不完整或重复，应为001..{expected_count}")
    if expected_count == 200:
        if distribution.get("dynamic") != 100:
            issues.append(f"动态片尾应为100，实际{distribution.get('dynamic')}")
        if distribution.get("pause") != 50 or distribution.get("spinner") != 50:
            issues.append(f"暂停/旋转应各50，实际 pause={distribution.get('pause')} spinner={distribution.get('spinner')}")
    if len(name_groups) > 1:
        issues.append("交付混入不同剧名/日期/缩写")

    return {"total": len(clips), "expected": expected_count, "passed": passed,
            "issues": issues, "distribution": distribution}


def deliver_clips(source_dir, export_dir, dry_run=False):
    """将渲染完成的视频复制到导出目录并 SHA-256 核验。"""
    source_dir = Path(source_dir)
    export_dir = Path(export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)

    clips = sorted(source_dir.glob("*.mp4"))
    if not clips:
        print("❌ 源目录无MP4文件")
        return []

    if dry_run:
        print(f"   [DRY RUN] 将复制 {len(clips)} 条到 {export_dir}")
        return [str(c) for c in clips]

    delivered = []
    mismatches = []
    for i, clip in enumerate(clips, 1):
        dst = export_dir / clip.name
        src_hash = sha256_file(clip)
        if dst.exists():
            if sha256_file(dst) == src_hash:
                delivered.append(str(dst))
                continue
            print(f"   ⚠️ 哈希不匹配, 覆盖: {clip.name}")
        shutil.copy2(clip, dst)
        if sha256_file(dst) != src_hash:
            mismatches.append(clip.name)
        else:
            delivered.append(str(dst))
        if i % 50 == 0:
            print(f"   [{i}/{len(clips)}] 复制中...")

    print(f"\n   ✅ 交付完成: {len(delivered)} 条")
    if mismatches:
        print(f"   ❌ 哈希不匹配: {len(mismatches)} 条")
    return delivered


# ── CLI ──────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="短剧广告五轨并发管道编排器 v2.3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 初始化项目
  python pipeline_orchestrator.py init --source "C:/drama" --output "C:/export" --date 2026.12.01

  # 查看状态
  python pipeline_orchestrator.py status --edit "C:/drama/edit"

  # 启动后台任务 (轨道B+C)
  python pipeline_orchestrator.py launch-background --edit "C:/drama/edit"

  # 并行渲染 (轨道D)
  python pipeline_orchestrator.py render-batch --edit "C:/drama/edit" --clips ranked_slots.json --workers 8

  # 定格尾 (轨道D)
  python pipeline_orchestrator.py make-freeze-tails --edit "C:/drama/edit" --workers 8

  # 拼接成片 (轨道D)
  python pipeline_orchestrator.py concat-final --edit "C:/drama/edit" --workers 8

  # 审计 (轨道E)
  python pipeline_orchestrator.py audit --render-dir "C:/drama/edit/render/final" --count 200

  # 交付 (轨道E)
  python pipeline_orchestrator.py deliver --render-dir "C:/drama/edit/render/final" --export "C:/export/drama-导出"
        """
    )
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init", help="初始化管道配置")
    p_init.add_argument("--source", required=True, help="源素材文件夹路径")
    p_init.add_argument("--output", required=True, help="导出父目录")
    p_init.add_argument("--date", required=True, help="交付日期 YYYY.MM.DD")
    p_init.add_argument("--abbr", default="SYY", help="人名缩写")
    p_init.add_argument("--voiceover", help="CTA口播音轨路径")
    p_init.add_argument("--language", help="素材语言或locale")
    p_init.add_argument("--voiceover-language", help="口播声明的语言或locale")
    p_init.add_argument("--workers", type=int, default=8, help="并行worker数")
    p_init.add_argument("--no-tts", action="store_true", help="禁用自动TTS，仅使用外部口播")

    p_status = sub.add_parser("status", help="查看管道状态")
    p_status.add_argument("--edit", required=True, help="edit目录路径")

    p_bg = sub.add_parser("launch-background", help="启动并行后台任务(轨道B+C)")
    p_bg.add_argument("--edit", required=True, help="edit目录路径")

    p_render = sub.add_parser("render-batch", help="并行渲染高光批次(轨道D)")
    p_render.add_argument("--edit", required=True, help="edit目录路径")
    p_render.add_argument("--clips", required=True, help="高光JSON路径")
    p_render.add_argument("--workers", type=int, default=8, help="并行worker数")

    p_freeze = sub.add_parser("make-freeze-tails", help="生成暂停/旋转定格尾(轨道D)")
    p_freeze.add_argument("--edit", required=True, help="edit目录路径")
    p_freeze.add_argument("--workers", type=int, default=8, help="并行worker数")

    p_concat = sub.add_parser("concat-final", help="拼接200条成片(轨道D)")
    p_concat.add_argument("--edit", required=True, help="edit目录路径")
    p_concat.add_argument("--workers", type=int, default=4, help="并行worker数")

    p_audit = sub.add_parser("audit", help="审计渲染结果(轨道E)")
    p_audit.add_argument("--render-dir", required=True, help="渲染输出目录")
    p_audit.add_argument("--count", type=int, default=200, help="期望数量")

    p_deliver = sub.add_parser("deliver", help="复制到导出目录+SHA-256核验(轨道E)")
    p_deliver.add_argument("--render-dir", required=True, help="渲染输出目录")
    p_deliver.add_argument("--export", required=True, help="导出目标目录")
    p_deliver.add_argument("--dry-run", action="store_true", help="仅预览不执行")

    args = parser.parse_args()
    if not getattr(args, "command", None):
        parser.print_help()
        return

    lock = None
    try:
        if args.command == "init":
            lock = acquire_project_lock(Path(args.source).resolve() / "edit")
        elif args.command in ("launch-background", "render-batch", "make-freeze-tails", "concat-final"):
            lock = acquire_project_lock(args.edit)
        if getattr(args, "edit", None):
            log_event(args.edit, "command_start", command=args.command)

        if args.command == "init":
            init_config(args.source, args.output, args.date, args.abbr,
                        args.voiceover, args.workers, args.language, args.voiceover_language,
                        args.no_tts)

        elif args.command == "status":
            print_status(args.edit)

        elif args.command == "launch-background":
            state = load_state(args.edit)
            state["tracks"]["B_masters"] = TRACK_RUNNING
            save_state(state)
            print("🔄 轨道B: 片尾母版预生成...")
            try:
                launch_cta_master(state)
                launch_pause_templates(state)
                state["tracks"]["B_masters"] = TRACK_DONE
                save_state(state)
                print("✅ 轨道B: 片尾母版完成")
            except Exception as e:
                state["tracks"]["B_masters"] = TRACK_FAILED
                save_state(state)
                print(f"❌ 轨道B失败: {e}")

            state["tracks"]["C_covers"] = TRACK_RUNNING
            save_state(state)
            print("\n🔄 轨道C: AI封面视频规格生成(可选)...")
            try:
                launch_cover_spec(state)
                state["tracks"]["C_covers"] = TRACK_PENDING
                save_state(state)
                print("✅ 轨道C: 封面规格就绪(可选, 不纳入200必交)")
            except Exception as e:
                state["tracks"]["C_covers"] = TRACK_FAILED
                save_state(state)
                print(f"❌ 轨道C失败: {e}")

        elif args.command == "render-batch":
            state = load_state(args.edit)
            clips_path = Path(args.clips)
            if not clips_path.exists():
                print(f"❌ 高光文件不存在: {clips_path}")
                sys.exit(1)
            with open(clips_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            items = data.get("highlights", data) if isinstance(data, dict) else data
            if isinstance(data, dict) and not isinstance(items, list):
                items = data.get("slots", [])
            if not isinstance(items, list):
                items = []

            out_dir = Path(args.edit) / "render"
            state["tracks"]["D_render"] = TRACK_RUNNING
            save_state(state)
            print(f"🔄 轨道D: 并行渲染 {len(items)} 条 (workers={args.workers})")
            t0 = time.time()
            results, errors = render_highlight_batch(items, out_dir, args.workers, state)
            elapsed = time.time() - t0
            print(f"\n✅ 渲染完成: {len(results)} 条成功, {len(errors)} 条失败, 耗时 {elapsed:.0f}s")
            for e in errors[:5]:
                print(f"   ❌ {e.get('item', {}).get('clip_id', '?')}: {e.get('error', 'unknown')}")
            state["artifacts"]["highlights_rendered"] = str(out_dir)
            state["tracks"]["D_render"] = TRACK_DONE if not errors else TRACK_FAILED
            save_state(state)

        elif args.command == "make-freeze-tails":
            state = load_state(args.edit)
            state["tracks"]["D_render"] = TRACK_RUNNING
            save_state(state)
            print(f"🔄 轨道D: 生成暂停/旋转定格尾 (workers={args.workers})")
            results, errors = make_freeze_tails(state, args.workers)
            print(f"\n✅ 定格尾完成: {len(results)} 条成功, {len(errors)} 条失败")
            for e in errors[:5]:
                print(f"   ❌ {e.get('item', {}).get('index', '?')}: {e.get('error', 'unknown')}")

        elif args.command == "concat-final":
            state = load_state(args.edit)
            state["tracks"]["D_render"] = TRACK_RUNNING
            save_state(state)
            print(f"🔄 轨道D: 拼接200条成片 (workers={args.workers})")
            results, errors = batch_concat_final(state, args.workers)
            print(f"\n✅ 拼接完成: {len(results)} 条成功, {len(errors)} 条失败")
            for e in errors[:5]:
                print(f"   ❌ {e.get('error', 'unknown')}")

        elif args.command == "audit":
            result = audit_clips(args.render_dir, args.count)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result["issues"]:
                sys.exit(1)

        elif args.command == "deliver":
            delivered = deliver_clips(args.render_dir, args.export, args.dry_run)
            print(f"交付清单: {len(delivered)} 条")

        else:
            parser.print_help()
    finally:
        if lock:
            release_project_lock(lock)


if __name__ == "__main__":
    main()