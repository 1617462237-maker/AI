#!/usr/bin/env python3
"""Mix the approved English CTA into an existing subtitled video without changing its image."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_VOICE = Path(__file__).resolve().parent.parent / "assets" / "approved-cta-voice.mp3"
DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def ffmpeg_executable() -> str:
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError("未找到 FFmpeg。安装 ffmpeg 或 imageio_ffmpeg 后重试。") from exc


def duration(ffmpeg: str, path: Path) -> float:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    match = DURATION_RE.search(proc.stderr)
    if match is None:
        raise RuntimeError(f"无法读取媒体时长：{path}\n{proc.stderr[-1200:]}")
    hours, minutes, seconds = match.groups()
    return 3600 * int(hours) + 60 * int(minutes) + float(seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description="将确认过的英文 CTA 口播混入已有字幕和 BGM 视频")
    parser.add_argument("--input", required=True, type=Path, help="现有已带字幕与BGM的视频")
    parser.add_argument("--output", required=True, type=Path, help="新 MP4 输出路径；必须位于已有 edit 目录")
    parser.add_argument("--voice", type=Path, default=DEFAULT_VOICE, help="经用户确认的新配音；默认技能资产")
    parser.add_argument("--start", type=float, default=2.0, help="口播进入时间，秒；默认 2.0")
    parser.add_argument("--duck", type=float, default=0.25, help="口播期间原音轨相对电平 0..1，默认 0.25")
    parser.add_argument("--voice-volume", type=float, default=0.84, help="口播增益，默认 0.84")
    parser.add_argument("--ffmpeg", help="ffmpeg 可执行文件，默认自动定位")
    args = parser.parse_args()

    source, voice, output = args.input.resolve(), args.voice.resolve(), args.output.resolve()
    for path in (source, voice):
        if not path.is_file():
            parser.error(f"输入文件不存在：{path}")
    if output.exists():
        parser.error(f"输出已存在，禁止覆盖：{output}")
    if not output.parent.is_dir() or output.parent.name.lower() != "edit":
        parser.error("请先在视频项目下创建 edit 目录，输出到该目录中的新文件")
    if output.suffix.lower() != ".mp4" or output in (source, voice):
        parser.error("输出应是不同于输入的 .mp4 新文件")
    if args.start < 0 or not 0 < args.duck <= 1 or not 0 < args.voice_volume <= 2:
        parser.error("参数范围无效：start>=0，0<duck<=1，0<voice-volume<=2")

    ffmpeg = args.ffmpeg or ffmpeg_executable()
    video_duration, voice_duration = duration(ffmpeg, source), duration(ffmpeg, voice)
    if args.start + voice_duration > video_duration - 0.08:
        parser.error(f"口播尾部会被截断：{args.start:.2f}+{voice_duration:.2f}s > 视频 {video_duration:.2f}s（需保留 0.08s 余量）")

    onset = max(0, args.start - 0.28)
    fade_end = args.start + 0.08
    span = max(0.001, fade_end - onset)
    duck = args.duck
    envelope = f"if(lt(t,{onset:.3f}),1,if(lt(t,{fade_end:.3f}),1-(t-{onset:.3f})*{(1-duck)/span:.5f},{duck:.4f}))"
    fade_out = max(0, video_duration - 0.04)
    voice_fade_out = max(0, voice_duration - 0.05)
    delay = round(args.start * 1000)
    filter_complex = (
        f"[0:a]aresample=48000,volume='{envelope}':eval=frame[bed];"
        f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
        f"afade=t=in:st=0:d=0.03,afade=t=out:st={voice_fade_out:.3f}:d=0.03,"
        f"volume={args.voice_volume:.3f},adelay={delay}:all=1[voice];"
        f"[bed][voice]amix=inputs=2:duration=first:normalize=0,"
        f"alimiter=limit=0.88:level=false,afade=t=out:st={fade_out:.3f}:d=0.04[mix]"
    )
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
               "-i", str(source), "-i", str(voice), "-filter_complex", filter_complex,
               "-map", "0:v:0", "-map", "[mix]", "-t", f"{video_duration:.3f}",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", "-metadata", "title=Short drama CTA with approved English voiceover",
               "-metadata", "comment=Approved voiceover: Watch the next episodes for free! Check source video music license before publishing.",
               str(output)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"合成失败：{result.stderr[-1500:]}")
    print(f"成片：{output}\n视频：{video_duration:.2f}s，口播：{args.start:.2f}s 入点、{voice_duration:.2f}s 时长。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(1)
