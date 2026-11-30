#!/usr/bin/env python3
"""
短剧广告并发管道编排器 (v2.2)
=================================
管理五轨并发执行，最大化吞吐效率。

管道架构:
  TRACK A (主线)    : 1a→转写→1b→1c→1d→1e   [关键路径, 不可跳过]
  TRACK B (片尾母版) : CTA母版 | 暂停模板        [1a完成后启动, 与A并行]
  TRACK C (AI封面)   : ImgGen×10→vfx×10→CTA   [零依赖, 立即启动]
  TRACK D (渲染拼接) : 1f→暂停片尾→拼接200条   [1e完成后启动]
  TRACK E (审计交付) : 审计→SHA256→复制        [D完成后启动]

用法:
  # 1. 生成项目配置
  python pipeline_orchestrator.py init \
      --source "C:/path/to/drama" \
      --output "C:/path/to/export" \
      --date 2026.12.01 --abbr SYY

  # 2. 启动所有可并行的后台任务
  python pipeline_orchestrator.py launch-background

  # 3. 检查各轨道状态
  python pipeline_orchestrator.py status

  # 4. 轨道D: 并行渲染 (1e排名完成后调用)
  python pipeline_orchestrator.py render-batch --batch-size 50 --workers 8

  # 5. 轨道E: 审计交付
  python pipeline_orchestrator.py audit
  python pipeline_orchestrator.py deliver
"""

import json
import sys
import subprocess
import shutil
import time
import os
import hashlib
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

# ── 常量 ──────────────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent
STATE_FILE_NAME = "pipeline_state.json"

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

# ── 工具函数 ──────────────────────────────────────────────────────────────

def ffmpeg():     return shutil.which("ffmpeg") or "ffmpeg"
def ffprobe():    return shutil.which("ffprobe") or "ffprobe"

def run_quiet(cmd, timeout=600):
    """静默执行命令，返回 (returncode, stdout, stderr)。"""
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr

def probe_video(path):
    """快速探测视频规格。"""
    rc, out, err = run_quiet([ffprobe(), "-v", "quiet", "-print_format", "json",
                               "-show_entries", "stream=width,height,r_frame_rate,codec_name",
                               "-show_entries", "format=duration", str(path)])
    if rc != 0:
        return None
    data = json.loads(out)
    video = next((s for s in data.get("streams", []) if "width" in s), None)
    if not video:
        return None
    fps_str = video.get("r_frame_rate", "30/1")
    num, den = fps_str.split("/")
    fps = float(num) / float(den) if den != "0" else 30
    dur = float(data.get("format", {}).get("duration", 0))
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": round(fps, 2),
        "duration": round(dur, 3),
        "codec": video.get("codec_name", "unknown"),
    }

def sha256_file(path):
    """计算文件 SHA-256。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def count_mp4s(directory):
    """统计目录下 MP4 数量。"""
    d = Path(directory)
    if not d.exists():
        return 0
    return len(list(d.glob("*.mp4")))


# ── 配置管理 ──────────────────────────────────────────────────────────────

def init_config(source_dir, output_dir, date_str, abbr="SYY",
                voiceover_path=None, workers=8):
    """生成项目配置文件 pipeline_state.json。"""
    source = Path(source_dir).resolve()
    output = Path(output_dir).resolve()
    edit = source / "edit"
    export = output / f"{source.name}-导出"

    if not source.exists():
        print(f"❌ 源文件夹不存在: {source}")
        sys.exit(1)

    # 扫描源视频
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
        "version": "2.2",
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
        },
        "sources": [],
        "tracks": {t: TRACK_PENDING for t in TRACKS},
        "artifacts": {
            "transcriptions": None,    # 转写缓存目录
            "story_summary": None,     # 1b 输出
            "genre_diagnosis": None,   # 1c 输出
            "highlights_json": None,   # 1d 输出
            "ranked_slots": None,      # 1e 输出
            "cta_master": None,        # 轨道B 输出
            "pause_overlay": None,     # 轨道B 输出
            "spinner_overlay": None,   # 轨道B 输出
            "cover_spec": None,        # 轨道C 输出
            "cover_videos": [],        # 轨道C 输出
            "highlights_rendered": None,  # 1f 输出
            "final_200": None,         # 轨道D 输出
            "final_210": None,         # 轨道D+E 输出
        },
        "stats": {
            "source_count": len(videos),
            "total_duration_sec": 0,
            "target_clips": 200,
            "target_total": 210,  # 200 + 10 cover
        },
        "voiceover_path": voiceover_path,
    }

    # 探测源视频
    for v in videos:
        info = probe_video(v)
        if info:
            config["sources"].append({
                "path": str(v),
                "name": v.name,
                "width": info["width"],
                "height": info["height"],
                "fps": info["fps"],
                "duration": info["duration"],
                "codec": info["codec"],
            })
            config["stats"]["total_duration_sec"] += info["duration"]
        else:
            config["sources"].append({
                "path": str(v),
                "name": v.name,
                "error": "无法探测",
            })

    # 写入配置
    state_path = edit / STATE_FILE_NAME
    edit.mkdir(parents=True, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    print(f"✅ 管道配置已生成: {state_path}")
    print(f"   剧名: {source.name}")
    print(f"   源视频: {len(videos)} 集, 总时长 {config['stats']['total_duration_sec']:.0f} 秒")
    print(f"   导出目录: {export}")
    print(f"\n📋 下一步: python pipeline_orchestrator.py status")
    return config


def load_state(edit_dir):
    """加载管道状态文件。"""
    state_path = Path(edit_dir) / STATE_FILE_NAME
    if not state_path.exists():
        print(f"❌ 状态文件不存在: {state_path}")
        print(f"   请先运行: python pipeline_orchestrator.py init --source ... --output ...")
        sys.exit(1)
    with open(state_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    """保存管道状态。"""
    state_path = Path(state["project"]["edit_dir"]) / STATE_FILE_NAME
    state["updated_at"] = datetime.now().isoformat()
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ── 状态查询 ──────────────────────────────────────────────────────────────

def print_status(edit_dir):
    """打印管道执行状态。"""
    s = load_state(edit_dir)
    p = s["project"]

    print("=" * 62)
    print(f"  管道状态: {p['drama_name']}")
    print(f"  日期: {p['date']}  |  缩写: {p['abbr']}  |  并发: {p['workers']} workers")
    print("=" * 62)

    # 源素材
    src_ok = sum(1 for v in s["sources"] if "error" not in v)
    src_err = len(s["sources"]) - src_ok
    print(f"\n  📁 源素材: {len(s['sources'])} 集 ({src_ok} 正常"
          + (f", {src_err} 异常" if src_err else "") + ")")

    # 五条轨道
    icons = {TRACK_PENDING: "⏳", TRACK_RUNNING: "🔄", TRACK_DONE: "✅",
             TRACK_FAILED: "❌", TRACK_SKIPPED: "⏭️"}
    print(f"\n  📊 轨道状态:")
    for tid, label in TRACKS.items():
        status = s["tracks"].get(tid, TRACK_PENDING)
        print(f"     {icons.get(status, '❓')} 轨道 {tid[0]}: {label} [{status}]")

    # 关键产物
    print(f"\n  📦 关键产物:")
    for key, label in [
        ("story_summary", "1b 剧情总览"),
        ("genre_diagnosis", "1c 题材诊断"),
        ("highlights_json", "1d 高光候选"),
        ("ranked_slots", "1e 排名槽位"),
        ("cta_master", "CTA动态母版"),
        ("cover_videos", "AI封面视频"),
        ("highlights_rendered", "高光渲染"),
        ("final_200", "200条成片"),
        ("final_210", "210条总交付"),
    ]:
        val = s["artifacts"].get(key)
        if isinstance(val, list):
            done = len(val)
            target = 10 if key == "cover_videos" else 200
            bar = "█" * (done * 10 // target) + "░" * (10 - done * 10 // target)
            print(f"     [{bar}] {label}: {done}/{target}")
        elif val and Path(str(val)).exists():
            print(f"     ✅ {label}: {val}")
        else:
            print(f"     ⬜ {label}: 未生成")

    # 下一步建议
    print(f"\n  💡 下一步:")
    pending_tracks = [tid for tid, st in s["tracks"].items() if st == TRACK_PENDING]
    if "A_analysis" in pending_tracks:
        print(f"     → 开始在对话中执行轨道A: 1a素材清点→转写→1b剧情总览")
    elif "B_masters" in pending_tracks or "C_covers" in pending_tracks:
        print(f"     → 启动并行轨道B+C: launch-background")
    elif "D_render" in pending_tracks:
        print(f"     → 开始轨道D渲染: render-batch")
    elif "E_deliver" in pending_tracks:
        print(f"     → 开始轨道E审计交付: audit → deliver")
    else:
        print(f"     🎉 全管道已完成!")
    print()


# ── 轨道B: 片尾母版预生成 ─────────────────────────────────────────────────

def launch_cta_master(state):
    """生成动态CTA母版（可在轨道A运行期间后台执行）。"""
    p = state["project"]
    edit = Path(p["edit_dir"])

    # 检查是否有已有口播音轨可复用
    vo_path = state.get("voiceover_path")
    if not vo_path or not Path(str(vo_path)).exists():
        print("⚠️  未找到口播音轨，跳过CTA母版预生成")
        print("   将在轨道D渲染时使用占位音轨")
        return False

    out_dir = edit / "cta_master_pregen"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "CTA_动态片尾_720x1280_30fps.mp4"

    if out_file.exists():
        print(f"   CTA母版已存在: {out_file}")
        state["artifacts"]["cta_master"] = str(out_file)
        save_state(state)
        return True

    # 生成5秒黑底CTA母版
    script = SCRIPT_DIR / "create_cta_master.py"
    if not script.exists():
        # 内联FFmpeg生成
        rc, _, err = run_quiet([
            ffmpeg(), "-y", "-f", "lavfi",
            "-i", "color=c=black:s=720x1280:d=5:r=30",
            "-i", str(vo_path),
            "-filter_complex",
            "[0:v]drawtext=text='Watch the next episodes':fontsize=28:fontcolor=white:"
            "borderw=2:bordercolor=black:x=(w-text_w)/2:y=960:"
            "enable='gte(t,0.5)':fontfile=/Windows/Fonts/arial.ttf,"
            "drawtext=text='for':fontsize=24:fontcolor=white:"
            "borderw=2:bordercolor=black:x=(w-text_w)/2:y=1005:"
            "enable='gte(t,0.5)':fontfile=/Windows/Fonts/arial.ttf,"
            "drawtext=text='FREE':fontsize=36:fontcolor=yellow:"
            "borderw=3:bordercolor=black:x=(w-text_w)/2:y=1050:"
            "enable='gte(t,0.5)':fontfile=/Windows/Fonts/arial.ttf[v];"
            "[1:a]adelay=500|500,apad,atrim=0:5[a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "aac", "-b:a", "128k", "-pix_fmt", "yuv420p",
            str(out_file)
        ])
        if rc != 0:
            print(f"❌ CTA母版生成失败: {err[-300:]}")
            return False
    else:
        # 使用项目专用脚本
        rc, _, err = run_quiet([
            sys.executable, str(script),
            "--voiceover", str(vo_path),
            "--output", str(out_file),
            "--width", "720", "--height", "1280", "--fps", "30"
        ], timeout=120)
        if rc != 0:
            print(f"❌ CTA母版生成失败: {err[-300:]}")
            return False

    state["artifacts"]["cta_master"] = str(out_file)
    save_state(state)
    print(f"   ✅ CTA母版预生成完成: {out_file}")
    return True


def launch_pause_templates(state):
    """预生成暂停图标和旋转加载圈模板叠加层。"""
    p = state["project"]
    edit = Path(p["edit_dir"])
    tmpl_dir = edit / "overlay_templates"
    tmpl_dir.mkdir(parents=True, exist_ok=True)

    results = {}

    # 暂停键图标 (透明PNG, 居中)
    pause_png = tmpl_dir / "pause_icon.png"
    if not pause_png.exists():
        # 生成一个简单的暂停图标 (双竖线, 白色半透明)
        rc, _, err = run_quiet([
            ffmpeg(), "-y", "-f", "lavfi",
            "-i", "color=c=white@0.0:s=720x1280:d=1:r=1",
            "-vf", (
                "drawbox=x=320:y=560:w=30:h=90:color=white@0.8:t=fill,"
                "drawbox=x=370:y=560:w=30:h=90:color=white@0.8:t=fill"
            ),
            "-vframes", "1", str(pause_png)
        ])
        if rc == 0:
            results["pause_overlay"] = str(pause_png)
            print(f"   ✅ 暂停图标: {pause_png}")
        else:
            print(f"   ⚠️ 暂停图标生成失败: {err[-200:]}")
    else:
        results["pause_overlay"] = str(pause_png)

    # 旋转加载圈 (4帧GIF风格PNG序列, 居中)
    spinner_dir = tmpl_dir / "spinner_frames"
    spinner_dir.mkdir(parents=True, exist_ok=True)
    existing = list(spinner_dir.glob("*.png"))
    if len(existing) < 4:
        for i in range(4):
            angle = i * 90
            out_frame = spinner_dir / f"spinner_{i:02d}.png"
            rc, _, err = run_quiet([
                ffmpeg(), "-y", "-f", "lavfi",
                "-i", f"color=c=white@0.0:s=720x1280:d=1:r=1",
                "-vf", (
                    f"drawtext=text='◌':fontsize=48:fontcolor=white@0.8:"
                    f"x=(w-text_w)/2:y=(h-text_h)/2:"
                    f"fontfile=/Windows/Fonts/segoeui.ttf"
                ),
                "-vframes", "1", str(out_frame)
            ])
            # Note: rotation via drawtext is limited; for production,
            # use a dedicated spinner animation script
        results["spinner_overlay"] = str(spinner_dir)
        print(f"   ✅ 旋转加载圈帧: {spinner_dir} ({len(list(spinner_dir.glob('*.png')))} 帧)")
    else:
        results["spinner_overlay"] = str(spinner_dir)

    state["artifacts"]["pause_overlay"] = results.get("pause_overlay")
    state["artifacts"]["spinner_overlay"] = results.get("spinner_overlay")
    save_state(state)
    return len(results) > 0


# ── 轨道C: AI封面视频 ────────────────────────────────────────────────────

def launch_cover_spec(state):
    """生成封面视频参数规格（10组 ImageGen prompt + video-fx 模板）。"""
    p = state["project"]
    edit = Path(p["edit_dir"])

    spec_path = edit / "cover_video_spec.json"
    if spec_path.exists():
        print(f"   封面规格已存在: {spec_path}")
        state["artifacts"]["cover_spec"] = str(spec_path)
        save_state(state)
        return str(spec_path)

    gen_script = SCRIPT_DIR / "generate_cover_videos.py"
    if gen_script.exists():
        rc, out, err = run_quiet([
            sys.executable, str(gen_script), "spec",
            "--drama", p["drama_name"],
            "--output", str(spec_path)
        ])
        if rc == 0:
            state["artifacts"]["cover_spec"] = str(spec_path)
            save_state(state)
            print(f"   ✅ 封面规格: {spec_path}")
            return str(spec_path)
        else:
            print(f"   ❌ 生成失败: {err[-300:]}")
            return None
    else:
        print(f"   ⚠️ generate_cover_videos.py 不存在, 跳过")
        return None


# ── 轨道D: 并行渲染 ──────────────────────────────────────────────────────

def render_highlight_batch(items, output_dir, workers=8):
    """
    并行渲染一批高光片段。
    items: list of dicts with source/start/end/clip_id
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    errors = []

    def render_one(item):
        src = Path(item["source"])
        dst = output_dir / f"{item['clip_id']}.mp4"
        if dst.exists():
            return {"clip_id": item["clip_id"], "path": str(dst), "status": "cached"}

        duration = item["end"] - item["start"]
        rc, _, err = run_quiet([
            ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", str(item["start"]), "-i", str(src),
            "-t", str(duration),
            "-map", "0:v:0", "-map", "0:a:0",
            "-vf", "fps=30,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k",
            "-movflags", "+faststart",
            str(dst)
        ], timeout=60)
        if rc == 0:
            return {"clip_id": item["clip_id"], "path": str(dst), "status": "rendered"}
        else:
            return {"clip_id": item["clip_id"], "error": err[-200:], "status": "failed"}

    total = len(items)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(render_one, item): item for item in items}
        for i, future in enumerate(as_completed(futures), 1):
            try:
                r = future.result()
                if r["status"] == "failed":
                    errors.append(r)
                else:
                    results.append(r)
            except Exception as e:
                errors.append({"clip_id": futures[future].get("clip_id", "?"), "error": str(e)})
            if i % 50 == 0 or i == total:
                print(f"   [{i}/{total}] 渲染中... ({len(results)} 完成, {len(errors)} 失败)")

    return results, errors


# ── 轨道E: 审计与交付 ────────────────────────────────────────────────────

def audit_clips(render_dir, expected_count=200):
    """审计渲染目录中的所有视频。"""
    render_dir = Path(render_dir)
    clips = sorted(render_dir.glob("*.mp4"))

    issues = []
    passed = 0
    sample_results = []

    # 数量检查
    if len(clips) != expected_count:
        issues.append(f"数量不匹配: 期望{expected_count}, 实际{len(clips)}")

    # 抽样检查 (前8条 + 均匀分布8条 = 16条)
    sample_indices = list(range(min(8, len(clips))))
    step = max(1, len(clips) // 8)
    sample_indices += list(range(step, len(clips), step))[:8]
    sample_indices = sorted(set(sample_indices))[:16]

    for idx in sample_indices:
        if idx >= len(clips):
            break
        clip = clips[idx]
        info = probe_video(clip)
        if not info:
            issues.append(f"#{idx+1} {clip.name}: 无法解码")
            continue

        item_issues = []
        if (info["width"], info["height"]) != (720, 1280):
            item_issues.append(f"尺寸 {info['width']}x{info['height']}")
        if abs(info["fps"] - 30) > 1:
            item_issues.append(f"帧率 {info['fps']}")
        if info["duration"] > 15.5:
            item_issues.append(f"超时 {info['duration']:.1f}s")

        if item_issues:
            issues.append(f"#{idx+1} {clip.name}: " + ", ".join(item_issues))
        else:
            passed += 1
            sample_results.append({"index": idx+1, "file": clip.name, "info": info})

    return {
        "total": len(clips),
        "expected": expected_count,
        "sampled": len(sample_indices),
        "passed": passed,
        "issues": issues,
        "samples": sample_results,
    }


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
            dst_hash = sha256_file(dst)
            if src_hash == dst_hash:
                delivered.append(str(dst))
                continue
            else:
                print(f"   ⚠️ 哈希不匹配, 覆盖: {clip.name}")

        shutil.copy2(clip, dst)
        dst_hash = sha256_file(dst)
        if src_hash != dst_hash:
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
    import argparse
    parser = argparse.ArgumentParser(
        description="短剧广告并发管道编排器 v2.2",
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
  python pipeline_orchestrator.py render-batch --edit "C:/drama/edit" \\
      --clips highlights.json --batch-size 50 --workers 8

  # 审计
  python pipeline_orchestrator.py audit --render-dir "C:/drama/edit/render" --count 200

  # 交付
  python pipeline_orchestrator.py deliver --render-dir "C:/drama/edit/render" \\
      --export "C:/export/drama-导出"
        """
    )
    sub = parser.add_subparsers(dest="command")

    # init
    p_init = sub.add_parser("init", help="初始化管道配置")
    p_init.add_argument("--source", required=True, help="源素材文件夹路径")
    p_init.add_argument("--output", required=True, help="导出父目录")
    p_init.add_argument("--date", required=True, help="交付日期 YYYY.MM.DD")
    p_init.add_argument("--abbr", default="SYY", help="人名缩写")
    p_init.add_argument("--voiceover", help="CTA口播音轨路径")
    p_init.add_argument("--workers", type=int, default=8, help="并行worker数")

    # status
    p_status = sub.add_parser("status", help="查看管道状态")
    p_status.add_argument("--edit", required=True, help="edit目录路径")

    # launch-background
    p_bg = sub.add_parser("launch-background", help="启动并行后台任务(轨道B+C)")
    p_bg.add_argument("--edit", required=True, help="edit目录路径")

    # render-batch
    p_render = sub.add_parser("render-batch", help="并行渲染高光批次(轨道D)")
    p_render.add_argument("--edit", required=True, help="edit目录路径")
    p_render.add_argument("--clips", required=True, help="高光JSON路径")
    p_render.add_argument("--batch-size", type=int, default=50, help="每批数量")
    p_render.add_argument("--workers", type=int, default=8, help="并行worker数")

    # audit
    p_audit = sub.add_parser("audit", help="审计渲染结果(轨道E)")
    p_audit.add_argument("--render-dir", required=True, help="渲染输出目录")
    p_audit.add_argument("--count", type=int, default=200, help="期望数量")

    # deliver
    p_deliver = sub.add_parser("deliver", help="复制到导出目录+SHA-256核验(轨道E)")
    p_deliver.add_argument("--render-dir", required=True, help="渲染输出目录")
    p_deliver.add_argument("--export", required=True, help="导出目标目录")
    p_deliver.add_argument("--dry-run", action="store_true", help="仅预览不执行")

    args = parser.parse_args()

    if args.command == "init":
        init_config(args.source, args.output, args.date, args.abbr,
                    args.voiceover, args.workers)

    elif args.command == "status":
        print_status(args.edit)

    elif args.command == "launch-background":
        state = load_state(args.edit)

        # 轨道B: CTA母版预生成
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

        # 轨道C: AI封面视频规格
        state["tracks"]["C_covers"] = TRACK_RUNNING
        save_state(state)
        print("\n🔄 轨道C: AI封面视频规格生成...")
        try:
            launch_cover_spec(state)
            state["tracks"]["C_covers"] = TRACK_PENDING  # 需要AI对话中完成ImageGen
            save_state(state)
            print("✅ 轨道C: 封面规格就绪, 等待对话中ImageGen+video-fx执行")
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
        if not isinstance(items, list):
            items = data.get("slots", []) if isinstance(data, dict) else []

        out_dir = Path(args.edit) / "render_batch"
        state["tracks"]["D_render"] = TRACK_RUNNING
        save_state(state)

        print(f"🔄 轨道D: 并行渲染 {len(items)} 条 (batch={args.batch_size}, workers={args.workers})")
        t0 = time.time()
        results, errors = render_highlight_batch(items, out_dir, args.workers)
        elapsed = time.time() - t0

        print(f"\n✅ 渲染完成: {len(results)} 条成功, {len(errors)} 条失败, 耗时 {elapsed:.0f}s")
        if errors:
            for e in errors[:5]:
                print(f"   ❌ {e['clip_id']}: {e.get('error', 'unknown')}")

        state["artifacts"]["highlights_rendered"] = str(out_dir)
        state["tracks"]["D_render"] = TRACK_DONE if not errors else TRACK_FAILED
        save_state(state)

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


if __name__ == "__main__":
    main()