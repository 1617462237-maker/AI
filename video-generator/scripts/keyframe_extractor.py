#!/usr/bin/env python3
"""
关键帧提取工具 —— 从视频中按场景变化检测提取代表性帧。

用法：
  python keyframe_extractor.py <video_path> --out <output_dir> [--threshold 0.3] [--max-frames 200]
"""

import subprocess
import sys
import os
import json
import argparse
from pathlib import Path


def get_video_info(video_path):
    """用 ffprobe 提取视频元数据"""
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", video_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ffprobe error: {result.stderr}", file=sys.stderr)
        sys.exit(1)
    info = json.loads(result.stdout)
    
    video_stream = None
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            video_stream = s
            break
    
    if not video_stream:
        print("No video stream found", file=sys.stderr)
        sys.exit(1)
    
    return {
        "duration": float(info["format"]["duration"]),
        "width": video_stream["width"],
        "height": video_stream["height"],
        "fps": eval(video_stream.get("avg_frame_rate", "0")),
        "codec": video_stream.get("codec_name", "unknown"),
    }


def extract_keyframes(video_path, output_dir, threshold=0.3, max_frames=200):
    """用 ffmpeg scene detection 提取关键帧"""
    os.makedirs(output_dir, exist_ok=True)
    
    # 先获取视频信息，估算合适的抽取间隔
    info = get_video_info(video_path)
    duration = info["duration"]
    
    # 场景检测 + 提取关键帧
    output_pattern = os.path.join(output_dir, "frame_%04d.png")
    
    # 根据时长调整 threshold（长视频用更宽松的阈值避免帧数爆炸）
    if duration > 600:  # >10分钟
        threshold = max(threshold, 0.5)
    elif duration > 300:  # >5分钟
        threshold = max(threshold, 0.4)
    
    cmd = [
        "ffmpeg", "-i", video_path,
        "-vf", f"select='gt(scene,{threshold})',scale=1920:-1",
        "-vsync", "vfr",
        "-frame_pts", "1",
        output_pattern,
        "-y"
    ]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ffmpeg error: {result.stderr}", file=sys.stderr)
        sys.exit(1)
    
    # 统计提取了多少帧
    frames = sorted(Path(output_dir).glob("frame_*.png"))
    frame_count = len(frames)
    
    # 如果提取帧数超过 max_frames，提高阈值重来
    if frame_count > max_frames:
        print(f"提取了 {frame_count} 帧，超过上限 {max_frames}，用更高阈值重试...")
        # 清理旧帧
        for f in frames:
            f.unlink()
        return extract_keyframes(video_path, output_dir, threshold + 0.1, max_frames)
    
    # 获取每帧在原视频中的时间戳
    frame_info = []
    for f in frames:
        # 从文件名解析帧号，并通过 ffprobe 获取精确 PTS
        frame_info.append({"file": str(f), "filename": f.name})
    
    # 用 ffprobe 获取每个关键帧的 pts_time
    for fi in frame_info:
        probe_cmd = [
            "ffprobe", "-v", "quiet",
            "-show_entries", "frame=pts_time",
            "-of", "csv=p=0",
            fi["file"]
        ]
        probe_result = subprocess.run(probe_cmd, capture_output=True, text=True)
        pts_line = probe_result.stdout.strip().split("\n")[0]
        try:
            fi["time_sec"] = round(float(pts_line), 2)
        except (ValueError, IndexError):
            fi["time_sec"] = None
    
    return {
        "video_info": info,
        "threshold_used": threshold,
        "total_frames_extracted": frame_count,
        "frames": frame_info,
    }


def main():
    parser = argparse.ArgumentParser(description="从视频提取关键帧")
    parser.add_argument("video", help="视频文件路径")
    parser.add_argument("--out", "-o", default="work/keyframes", help="输出目录 (默认 work/keyframes)")
    parser.add_argument("--threshold", "-t", type=float, default=0.3, 
                        help="场景变化检测阈值 0.1-1.0 (默认 0.3，越小越敏感)")
    parser.add_argument("--max-frames", "-m", type=int, default=200,
                        help="最大提取帧数 (默认 200)")
    args = parser.parse_args()
    
    if not os.path.exists(args.video):
        print(f"视频文件不存在: {args.video}", file=sys.stderr)
        sys.exit(1)
    
    print(f"分析视频: {args.video}")
    result = extract_keyframes(args.video, args.out, args.threshold, args.max_frames)
    
    print(f"\n=== 视频信息 ===")
    print(f"分辨率: {result['video_info']['width']}×{result['video_info']['height']}")
    print(f"帧率: {result['video_info']['fps']:.2f} fps")
    print(f"时长: {result['video_info']['duration']:.1f} 秒")
    print(f"编码: {result['video_info']['codec']}")
    
    print(f"\n=== 提取结果 ===")
    print(f"场景阈值: {result['threshold_used']}")
    print(f"提取帧数: {result['total_frames_extracted']}")
    print(f"输出目录: {os.path.abspath(args.out)}")
    
    # 输出 JSON 供 AI 消费
    json_path = os.path.join(args.out, "keyframes_meta.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"元数据已存: {json_path}")


if __name__ == "__main__":
    main()