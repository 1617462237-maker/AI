# -*- coding: utf-8 -*-
"""从参考帧提取"镂空文字层"（透明背景 + 文字像素原色 + alpha），供跟随贴字使用。

用法:
    python extract_text_layer.py --ref <参考帧图片> [--out text_only.png] [--pad 8]

原理（验证过的方案）:
    1. RapidOCR 定位参考帧中所有文字框 -> union 外扩 pad 像素
    2. 框内按"白字高亮"抠文字像素：HSV V>=140 且 S<=150
    3. 形态学膨胀纳入描边 -> 高斯羽化 -> 输出 RGBA PNG（镂空：背景 alpha=0）

要求参考帧是文字完整清晰的时刻（一般取成片 0.5s 或文字消失前最后完整帧）。
若文字不是白/亮色，需要按实际情况调整抠字策略（脚本会给出白像素数提示）。
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np


def imread(path):
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise FileNotFoundError(str(path))
    return cv2.imdecode(data, cv2.IMREAD_UNCHANGED)


def imwrite(path, img):
    ok, buf = cv2.imencode('.png', img)
    if not ok:
        raise RuntimeError('encode failed: %s' % path)
    buf.tofile(str(path))


def get_ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def ocr_boxes(path):
    engine = get_ocr_engine()
    result, _ = engine(str(path))
    out = []
    if result:
        for box, txt, conf in result:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            out.append((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)),
                        str(txt).strip(), float(conf)))
    return out


def main():
    ap = argparse.ArgumentParser(description='提取镂空文字层 RGBA PNG')
    ap.add_argument('--ref', required=True, help='参考帧图片（文字完整清晰时刻）')
    ap.add_argument('--out', default=None, help='输出 PNG 路径（默认与参考帧同目录 text_only.png）')
    ap.add_argument('--pad', type=int, default=8, help='文字 union 框外扩像素')
    ap.add_argument('--min-white', type=int, default=50, help='白字像素下限，低于则中止')
    a = ap.parse_args()

    ref_path = Path(a.ref)
    out_path = Path(a.out) if a.out else ref_path.parent / 'text_only.png'

    ref = imread(ref_path)
    if ref is None:
        sys.exit('FATAL: 无法读取参考帧')
    print('    ref frame:', ref.shape)
    H, W = ref.shape[:2]

    hits = ocr_boxes(ref_path)
    print('[1] OCR 定位参考帧文字框, hits:', hits)

    bands = None
    if not hits:
        # 艺术字封面 OCR 检不出：回退到白字带检测，只抠各文字带内部的白像素
        import json as _json
        import visual_text
        bands, _meta = visual_text.detect_bands(ref)
        print('    OCR 无结果 -> 白字带检测: %d 个带' % len(bands))
        if not bands:
            sys.exit('FATAL: 参考帧 OCR 无文字且白字带检测为空，需人工确认')

    if bands:
        # 各带外扩 pad 得到 union 框
        pad = a.pad
        by0 = max(0, int(min(b['y0'] for b in bands) * H) - pad)
        by1 = min(H, int(max(b['y1'] for b in bands) * H) + pad)
        bx0 = max(0, int(min(b['x0'] for b in bands) * W) - pad)
        bx1 = min(W, int(max(b['x1'] for b in bands) * W) + pad)
        # 全图白 mask 仅在带内保留
        full_wm = white_mask_full(ref)
        allowed = np.zeros((H, W), np.uint8)
        for b in bands:
            y0 = max(0, int(b['y0'] * H) - pad)
            y1 = min(H, int(b['y1'] * H) + pad)
            x0 = max(0, int(b['x0'] * W) - pad)
            x1 = min(W, int(b['x1'] * W) + pad)
            allowed[y0:y1, x0:x1] = 1
        wm = full_wm[by0:by1, bx0:bx1] & allowed[by0:by1, bx0:bx1]
        crop = ref[by0:by1, bx0:bx1]
        # 供 patch 用的带框（参考帧全图坐标系，像素）
        bands_px = [[max(0, int(b['x0'] * W) - pad), max(0, int(b['y0'] * H) - pad),
                     min(W, int(b['x1'] * W) + pad), min(H, int(b['y1'] * H) + pad)]
                    for b in bands]
        bands_file = out_path.parent / 'text_bands.json'
        with open(str(bands_file), 'w', encoding='utf-8') as f:
            _json.dump(dict(bands=bands_px, source='visual_white_bands'), f, ensure_ascii=False)
        print('    bands fallback union box: x=%d..%d y=%d..%d, bands_file=%s'
              % (bx0, bx1, by0, by1, bands_file))
        x0, y0, x1, y1 = bx0, by0, bx1, by1
    else:
        x0 = max(0, min(h[0] for h in hits) - a.pad)
        y0 = max(0, min(h[1] for h in hits) - a.pad)
        x1 = min(W, max(h[2] for h in hits) + a.pad)
        y1 = min(H, max(h[3] for h in hits) + a.pad)
        print('    union box: x=%d..%d y=%d..%d (w=%d h=%d)' % (x0, x1, y0, y1, x1 - x0, y1 - y0))
        crop = ref[y0:y1, x0:x1]
        wm = white_mask_full(crop)

    n_white = int(wm.sum())
    print('    white text pixels in box:', n_white)
    if n_white < a.min_white:
        sys.exit('FATAL: 白字像素过少(%d)，文字可能非白色，需人工确认' % n_white)

    # 膨胀纳入描边 + 羽化边缘
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    alpha = cv2.dilate(wm, kernel, iterations=2).astype(np.float32)
    alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=1.0)
    alpha = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)

    b, g, r = cv2.split(crop)
    rgba = cv2.merge([b, g, r, alpha])
    imwrite(out_path, rgba)
    print('    文字层已保存:', out_path, '尺寸', rgba.shape)

    # 供 patch_text_follow.py 使用的 union 框信息
    print('BOX=%d,%d,%d,%d' % (x0, y0, x1, y1))
    print('DONE')


def white_mask_full(img):
    """白字高亮 mask：HSV V>=140 且 S<=150。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 2] >= 140) & (hsv[:, :, 1] <= 150)).astype(np.uint8)


if __name__ == '__main__':
    main()
