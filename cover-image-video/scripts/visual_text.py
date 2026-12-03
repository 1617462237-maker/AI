# -*- coding: utf-8 -*-
"""艺术字封面的视觉白字带检测：OCR 检不出艺术字时的替代基线/门禁传感器。

思路: 封面标题为白色艺术字，用 HSV 白像素 mask(V>=140 且 S<=150)按行统计，
把"连续白字行带"当作文字存在性证据。返回归一化坐标(相对画面宽高)，
可跨封面(1080x1440)与成片帧(720x1280)直接比较。

不替代 OCR 基线：仅当 OCR 完全检不出文字时作为回退模式(视觉模式)。
"""
import cv2
import numpy as np


def imread(path):
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise FileNotFoundError(str(path))
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def white_mask(img_bgr):
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 2] >= 140) & (hsv[:, :, 1] <= 150)).astype(np.uint8)


def detect_bands(img_bgr, min_row_frac=0.02, gap_px_frac=0.02,
                 min_h_frac=0.008, min_w_frac=0.03, min_area_frac=0.0012):
    """检测白字行带，返回归一化 band 列表 + 元信息。

    每个 band: dict(y0, y1, x0, x1, area, yc) 均为 0..1 相对值。
    """
    H, W = img_bgr.shape[:2]
    mask = white_mask(img_bgr)
    rowsum = mask.sum(axis=1).astype(float)
    active = rowsum >= W * min_row_frac
    gap = max(1, int(gap_px_frac * H))
    bands = []
    y = 0
    while y < H:
        if not active[y]:
            y += 1
            continue
        y0 = y
        while y < H and active[y]:
            y += 1
        y1 = y - 1
        # 间隙小于 gap 的相邻带合并
        if bands and y0 - bands[-1]['y1'] - 1 <= gap:
            bands[-1]['y1'] = y1
        else:
            cols = np.where(mask[y0:y1 + 1].any(axis=0))[0]
            if cols.size:
                bands.append(dict(y0=y0, y1=y1, x0=int(cols[0]), x1=int(cols[-1])))
        y += 1
    out = []
    for b in bands:
        h = b['y1'] - b['y0'] + 1
        w = b['x1'] - b['x0'] + 1
        area = int(mask[b['y0']:b['y1'] + 1, b['x0']:b['x1'] + 1].sum())
        if h < min_h_frac * H or w < min_w_frac * W or area < min_area_frac * W * H:
            continue
        out.append(dict(y0=b['y0'] / H, y1=b['y1'] / H, x0=b['x0'] / W,
                        x1=b['x1'] / W, area=area, yc=(b['y0'] + b['y1']) / 2.0 / H))
    return out, dict(n_white=int(mask.sum()), W=W, H=H)


def envelope(bands, pad=0.03):
    """bands 的 y 包络(归一化)，外扩 pad。返回 (env0, env1)。"""
    if not bands:
        return (0.0, 1.0)
    e0 = min(b['y0'] for b in bands) - pad
    e1 = max(b['y1'] for b in bands) + pad
    return (max(0.0, e0), min(1.0, e1))


def coverage(bands, env):
    """band 行区间对包络 [env0,env1] 的覆盖比例(连续区间并集)。"""
    if env[1] <= env[0]:
        return 0.0
    segs = []
    for b in bands:
        s0 = max(b['y0'], env[0])
        s1 = min(b['y1'], env[1])
        if s1 > s0:
            segs.append((s0, s1))
    if not segs:
        return 0.0
    segs.sort()
    total, cur0, cur1 = 0.0, segs[0][0], segs[0][1]
    for s0, s1 in segs[1:]:
        if s0 <= cur1:
            cur1 = max(cur1, s1)
        else:
            total += cur1 - cur0
            cur0, cur1 = s0, s1
    total += cur1 - cur0
    return min(1.0, total / (env[1] - env[0]))


def outside_bands(bands, env, margin=0.08):
    """包络外(再外扩 margin)的可疑白字带 = 疑似新增字幕，供人工复核。"""
    mid = (env[0] + env[1]) / 2.0
    half = (env[1] - env[0]) / 2.0 + margin
    return [b for b in bands if abs(b['yc'] - mid) > half]


def baseline_from_image(path_or_img):
    """建立视觉基线：返回 dict(bands, envelope, meta) 或 None(无白字带)。"""
    import os
    img = (imread(path_or_img) if isinstance(path_or_img, (str, os.PathLike))
           else path_or_img)
    bands, meta = detect_bands(img)
    if not bands:
        return None
    return dict(bands=bands, envelope=envelope(bands), meta=meta)
