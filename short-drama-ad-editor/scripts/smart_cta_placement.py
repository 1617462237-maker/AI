#!/usr/bin/env python3
"""
智能 CTA 文字避让检测模块 (v1.1)

用途：检测图生视频关键帧底部/顶部区域的文字，返回 CTA 放置决策。
原理：基于 cv2 边缘检测 + 形态学分析识别叠加文字区域，无需外部 OCR 引擎。
v1.1 新增: --batch 批量扫描目录模式。

TikTok 安全框参考 (720×1280):
  来源: TikTok Creator Portal / 各主流竖屏视频平台安全区建议
  - 顶部危险区: y < 167px (≈13%) — 可能被 UI 搜索栏/昵称遮挡
  - 底部危险区: y > 960px (≈75%) — 可能被 UI 按钮/描述文字遮挡
  - 右侧危险区: x > 612px (≈85%) — 可能被互动按钮遮挡
  - 左侧危险区: x < 43px  (≈6%)  — 边缘裁切风险

  CTA 安全放置区: x∈[130, 590], y∈[200, 900]

决策规则:
  - 底部(下 25%)有文字 → CTA 放顶部安全区内 (y≈250px)
  - 上下都有文字    → 不添加 CTA 文字，但保留口播配音
  - 底部无文字      → 默认安全区内下部 (y≈780px)，居中
"""

import cv2
import numpy as np
from pathlib import Path
import subprocess
import json
import sys
import tempfile
import os


# ── TikTok Safe Zone (720×1280) ──────────────────────────────────────────
SAFE_ZONE = {
    "top_danger_y_max": 167,       # 顶部危险区下边界
    "bottom_danger_y_min": 960,    # 底部危险区上边界
    "right_danger_x_min": 612,     # 右侧危险区左边界
    "left_danger_x_max": 43,       # 左侧危险区右边界
    "cta_safe_x_start": 130,       # CTA 安全放置左边界
    "cta_safe_x_end": 590,         # CTA 安全放置右边界
    "default_bottom_y": 780,       # 安全区内下部中心，多语言行高预留
    "fallback_top_y": 250,         # 底部有文字时的顶部备用位置
}

# Detection thresholds
TEXT_DETECT_MIN_CONTOUR_AREA = 40   # 最小轮廓面积 (排除噪点)
TEXT_DETECT_MAX_CONTOUR_AREA = 8000 # 最大轮廓面积 (排除大色块)
TEXT_DETECT_MIN_ASPECT_RATIO = 0.1  # 文字轮廓最小宽高比
TEXT_DETECT_MAX_ASPECT_RATIO = 15.0 # 文字轮廓最大宽高比
TEXT_DETECT_MIN_DENSITY = 0.002     # 区域内文字轮廓密度阈值


def extract_keyframe(video_path: str, output_path: str = None,
                     time_sec: float = None) -> str:
    """从视频提取关键帧（默认中间帧）为 PNG。"""
    if output_path is None:
        output_path = tempfile.mktemp(suffix=".png")

    if time_sec is None:
        # 获取视频时长
        probe_cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_entries", "format=duration", video_path
        ]
        result = subprocess.run(probe_cmd, capture_output=True, text=True)
        info = json.loads(result.stdout)
        duration = float(info["format"]["duration"])
        time_sec = duration / 2  # 取中间帧

    extract_cmd = [
        "ffmpeg", "-y", "-ss", str(time_sec), "-i", video_path,
        "-vframes", "1", "-q:v", "2", output_path
    ]
    subprocess.run(extract_cmd, capture_output=True, check=True)
    return output_path


def _detect_text_in_region(gray: np.ndarray, x_start: int, x_end: int,
                           y_start: int, y_end: int) -> dict:
    """
    在指定区域内检测文字特征。
    返回 {"has_text": bool, "density": float, "contour_count": int}
    """
    h, w = gray.shape
    y_start = max(0, y_start)
    y_end = min(h, y_end)
    x_start = max(0, x_start)
    x_end = min(w, x_end)

    if y_end <= y_start or x_end <= x_start:
        return {"has_text": False, "density": 0.0, "contour_count": 0}

    region = gray[y_start:y_end, x_start:x_end]
    region_area = region.shape[0] * region.shape[1]

    # Canny 边缘检测
    edges = cv2.Canny(region, 50, 150)

    # 膨胀连接相邻边缘（文字笔画）
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    dilated = cv2.dilate(edges, kernel, iterations=1)

    # 找轮廓
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL,
                                    cv2.CHAIN_APPROX_SIMPLE)

    # 过滤：符合文字特征的轮廓（小面积、合理宽高比）
    text_contours = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < TEXT_DETECT_MIN_CONTOUR_AREA:
            continue
        if area > TEXT_DETECT_MAX_CONTOUR_AREA:
            continue
        x, y, cw, ch = cv2.boundingRect(cnt)
        if ch == 0:
            continue
        aspect = cw / ch
        if TEXT_DETECT_MIN_ASPECT_RATIO <= aspect <= TEXT_DETECT_MAX_ASPECT_RATIO:
            text_contours.append(cnt)

    density = len(text_contours) / region_area if region_area > 0 else 0
    has_text = density >= TEXT_DETECT_MIN_DENSITY and len(text_contours) >= 3

    return {
        "has_text": has_text,
        "density": round(density, 6),
        "contour_count": len(text_contours),
    }


def analyze_frame(frame_path: str, target_width: int = 720,
                  target_height: int = 1280) -> dict:
    """
    分析单帧图片，检测顶部和底部文字区域。
    返回完整的放置决策字典。
    """
    img = cv2.imread(frame_path)
    if img is None:
        raise FileNotFoundError(f"无法读取图片: {frame_path}")

    h, w = img.shape[:2]

    # 缩放到目标尺寸进行检测（安全框比例相对于 720×1280）
    scale_x = target_width / w
    scale_y = target_height / h

    # 检测区域（原图坐标）
    top_y_end = int(SAFE_ZONE["top_danger_y_max"] / scale_y)
    bottom_y_start = int(SAFE_ZONE["bottom_danger_y_min"] / scale_y)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # 检测顶部 13% 区域
    top_result = _detect_text_in_region(gray, 0, w, 0, top_y_end)

    # 检测底部 25% 区域
    bottom_result = _detect_text_in_region(gray, 0, w, bottom_y_start, h)

    # ── 决策逻辑 ──
    bottom_has_text = bottom_result["has_text"]
    top_has_text = top_result["has_text"]

    if bottom_has_text and top_has_text:
        placement = "skip_text"
        cta_y = None
        reason = "上下均有文字，跳过CTA文字叠加，仅保留口播配音"
    elif bottom_has_text:
        placement = "top"
        cta_y = SAFE_ZONE["fallback_top_y"]
        reason = f"底部检测到文字(density={bottom_result['density']}), CTA移至顶部 y={cta_y}px"
    else:
        placement = "bottom"
        cta_y = SAFE_ZONE["default_bottom_y"]
        reason = "底部无文字，使用默认底部位置"

    return {
        "frame_path": frame_path,
        "frame_size": f"{w}x{h}",
        "target_size": f"{target_width}x{target_height}",
        "top_detection": top_result,
        "bottom_detection": bottom_result,
        "decision": {
            "placement": placement,
            "cta_y_px": cta_y,
            "cta_x_range": [SAFE_ZONE["cta_safe_x_start"],
                            SAFE_ZONE["cta_safe_x_end"]],
            "reason": reason,
        },
        "safe_zone": SAFE_ZONE,
    }


def check_video(video_path: str) -> dict:
    """一站式检测：从视频提取关键帧并分析。"""
    frame_path = extract_keyframe(video_path)
    try:
        result = analyze_frame(frame_path)
        return result
    finally:
        # 清理临时帧
        if os.path.exists(frame_path) and "/tmp" in frame_path or "\\Temp" in frame_path:
            try:
                os.unlink(frame_path)
            except OSError:
                pass


def batch_check(directory: str, output_report: str = None) -> list:
    """
    批量扫描目录下所有视频，输出 CTA 放置决策报告。
    返回 [{path, decision, reason}, ...]。
    """
    d = Path(directory)
    video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
    videos = sorted([f for f in d.glob("*") if f.suffix.lower() in video_exts])

    if not videos:
        print(f"⚠️ 目录 {directory} 中无视频文件")
        return []

    results = []
    stats = {"bottom": 0, "top": 0, "skip_text": 0, "error": 0}

    print(f"🔍 批量扫描 {len(videos)} 个视频...")
    for i, v in enumerate(videos, 1):
        try:
            frame_path = extract_keyframe(str(v))
            result = analyze_frame(frame_path)
            decision = result["decision"]
            results.append({
                "path": str(v),
                "name": v.name,
                "placement": decision["placement"],
                "cta_y_px": decision["cta_y_px"],
                "reason": decision["reason"],
            })
            stats[decision["placement"]] = stats.get(decision["placement"], 0) + 1
            if i % 10 == 0 or i == len(videos):
                print(f"   [{i}/{len(videos)}] {v.name}: {decision['placement']}")
            # 清理临时帧
            if os.path.exists(frame_path):
                try:
                    os.unlink(frame_path)
                except OSError:
                    pass
        except Exception as e:
            results.append({
                "path": str(v),
                "name": v.name,
                "placement": "error",
                "cta_y_px": None,
                "reason": str(e),
            })
            stats["error"] += 1
            print(f"   [{i}/{len(videos)}] {v.name}: ❌ {e}")

    report = {
        "scanned": len(videos),
        "stats": stats,
        "results": results,
    }

    if output_report:
        report_path = Path(output_report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        if report_path.suffix == ".csv":
            import csv
            with open(report_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=["name", "placement", "cta_y_px", "reason"])
                writer.writeheader()
                for r in results:
                    writer.writerow({k: r[k] for k in ["name", "placement", "cta_y_px", "reason"]})
        else:
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\n✅ 报告已保存: {report_path}")

    return results


# ── CLI ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="智能CTA文字避让检测 v1.1")
    subparsers = parser.add_subparsers(dest="mode")

    # 单文件模式
    p_single = subparsers.add_parser("single", help="检测单个视频/图片")
    p_single.add_argument("path", help="视频或图片路径")

    # 批量模式
    p_batch = subparsers.add_parser("batch", help="批量扫描目录下所有视频")
    p_batch.add_argument("directory", help="视频目录路径")
    p_batch.add_argument("--output", "-o", help="输出报告路径 (.json 或 .csv)")

    args = parser.parse_args()

    if args.mode == "single":
        input_path = Path(args.path)
        if not input_path.exists():
            print(json.dumps({"error": f"文件不存在: {input_path}"}, ensure_ascii=False))
            sys.exit(2)

        ext = input_path.suffix.lower()
        video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
        try:
            if ext in video_exts:
                result = check_video(str(input_path))
            else:
                result = analyze_frame(str(input_path))
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except Exception as e:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            sys.exit(3)

    elif args.mode == "batch":
        results = batch_check(args.directory, args.output)
        if not results:
            sys.exit(1)

    else:
        # 兼容旧用法: 直接传路径 = single模式
        if len(sys.argv) >= 2:
            input_path = Path(sys.argv[1])
            if input_path.exists():
                ext = input_path.suffix.lower()
                video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
                try:
                    if ext in video_exts:
                        result = check_video(str(input_path))
                    else:
                        result = analyze_frame(str(input_path))
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                except Exception as e:
                    print(json.dumps({"error": str(e)}, ensure_ascii=False))
                    sys.exit(3)
            else:
                print(json.dumps({"error": f"文件不存在: {input_path}"}, ensure_ascii=False))
                sys.exit(2)
        else:
            parser.print_help()