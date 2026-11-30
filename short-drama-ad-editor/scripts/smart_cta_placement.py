#!/usr/bin/env python3
"""
智能 CTA 文字避让检测模块 (v1.0)

用途：检测图生视频关键帧底部/顶部区域的文字，返回 CTA 放置决策。
原理：基于 cv2 边缘检测 + 形态学分析识别叠加文字区域，无需外部 OCR 引擎。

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
  - 底部无文字      → 默认底部 (y≈1050px)，居中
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
    "default_bottom_y": 1050,      # 默认底部 CTA 位置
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


# ── CLI ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python smart_cta_placement.py <video_or_image_path>")
        print("      输出 JSON 检测结果与 CTA 放置决策")
        sys.exit(1)

    input_path = sys.argv[1]
    input_path = Path(input_path)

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