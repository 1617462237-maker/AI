# -*- coding: utf-8 -*-
"""快速定位：每条视频抽 16~24 帧 OCR，聚类出字幕带、固定贴片、片尾卡贴片，生成该条专属 layout.json。
只定位一次，不扫全片；片尾卡多抽帧防换版。"""
import argparse, difflib, os, sys
import cv2, numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import get_ocr, probe_video, save_json

# OCR 延迟到 get_ocr() 内 import（需先注入 GPU 版 onnxruntime 路径）
RapidOCR = True


def norm(s):
    return "".join(ch.lower() for ch in s if ch.isalnum())


def sim(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def iou(a, b):
    x0 = max(a[0], b[0]); y0 = max(a[1], b[1]); x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    ua = (a[2]-a[0])*(a[3]-a[1]); ub = (b[2]-b[0])*(b[3]-b[1])
    return inter / max(ua + ub - inter, 1)


def ocr_frame(ocr, fr):
    res, _ = ocr(fr)
    out = []
    for bx, t, s in (res or []):
        if float(s) < 0.45:
            continue
        out.append(dict(box=[int(min(p[0] for p in bx)), int(min(p[1] for p in bx)),
                             int(max(p[0] for p in bx)), int(max(p[1] for p in bx))],
                        text=t.strip(), score=round(float(s), 2)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if RapidOCR is None:
        raise SystemExit("需要 rapidocr_onnxruntime")

    info = probe_video(a.src)
    W, H = info["width"], info["height"]
    n = info["frames"]
    fps = info["fps"]
    ocr = get_ocr()

    # 采样：均匀 16 帧 + 片尾 12 帧（每 2 帧），去重
    picks = set(int(round(i * (n - 1) / 15)) for i in range(16))
    for i in range(max(0, n - 24), n, 2):
        picks.add(i)
    picks = sorted(p for p in picks if 0 <= p < n)

    cap = cv2.VideoCapture(a.src)
    samples = []
    for fi in picks:
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, fr = cap.read()
        if not ok:
            continue
        items = ocr_frame(ocr, fr)
        if items:
            samples.append((fi, items))
    cap.release()

    # 位置聚类（同位置同文本变体合并）
    clusters = []
    for fi, items in samples:
        for it in items:
            placed = False
            for c in clusters:
                if iou(it["box"], c["box"]) > 0.42:
                    c["items"].append((fi, it["text"], it["box"]))
                    placed = True
                    break
            if not placed:
                clusters.append(dict(box=list(it["box"]), items=[(fi, it["text"], it["box"])]))

    overlays = []
    dyn_lower = []
    for c in clusters:
        texts = [x[1] for x in c["items"]]
        frames = [x[0] for x in c["items"]]
        occ = len(set(frames))
        uniq = []
        for t in texts:
            if not any(sim(t, u) > 0.80 for u in uniq):
                uniq.append(t)
        boxes = [x[2] for x in c["items"]]
        b = [min(x[0] for x in boxes), min(x[1] for x in boxes),
             max(x[2] for x in boxes), max(x[3] for x in boxes)]
        cy = (b[1] + b[3]) / 2
        bh = b[3] - b[1]; bw = b[2] - b[0]
        # 底部/顶部常驻声明（"内容由AI生成…""本故事纯属虚构…"）不是字幕。
        # 2026-12-19 修：原来只硬排最后 90px，声明下沿距底 109px 就漏网，
        # 还因出现次数最多变成"字幕主簇"，字幕带被撑到 287px、声明被当台词配音。
        # 两条判据并用：
        #  ① 比例阈值：竖屏底部 14%（=y>1100）、横屏底部 7%
        #  ② 常驻条带：全片出现率>=55% + 文本<=2 种 + 贴底/贴顶（底边>80%H 或 顶边<6%H）
        bottom_cut = int(H * (0.86 if H > W else 0.93))
        is_bottom_strip = b[3] > bottom_cut
        persist_strip = (occ >= max(3, 0.55 * len(picks)) and len(uniq) <= 2
                         and (b[3] > 0.80 * H or b[1] < 0.06 * H))
        # 画面中下部的宽文字块优先当字幕（即使采样里只出现 1-2 种文本）
        in_sub_zone = ((not is_bottom_strip) and (not persist_strip)
                       and 0.42 * H <= cy <= 0.95 * H and bh <= 0.25 * H and bw >= 0.15 * W and b[0] < 0.30 * W and b[2] > 0.70 * W)
        is_dialogue = in_sub_zone or ((not is_bottom_strip) and (not persist_strip) and len(uniq) >= 2 and 0.36 * H <= cy <= 0.95 * H and bh <= 0.24 * H and bw >= 0.14 * W)
        static = persist_strip or (not is_dialogue and len(uniq) <= 2 and occ >= max(2, 0.06 * len(picks)))
        if static or (occ >= max(2, 0.06 * len(picks)) and not is_dialogue):
            best = max(set(texts), key=texts.count)
            overlays.append(dict(bbox=b, text=best, first_frame=min(frames), last_frame=max(frames),
                                 occurrences=occ, n_uniq=len(uniq)))
        elif is_dialogue or ((not is_bottom_strip) and (not persist_strip) and 0.36 * H <= cy <= 0.95 * H and bh <= 0.24 * H and occ >= 2):
            dyn_lower.append(dict(bbox=b, occ=occ, n_uniq=len(uniq)))

    band = None
    if dyn_lower:
        y0 = max(0, int(np.percentile([c["bbox"][1] for c in dyn_lower], 5)) - 10)
        y1 = min(H, int(np.percentile([c["bbox"][3] for c in dyn_lower], 95)) + 10)
        band = [y0, y1]
    else:
        # 兜底：中部偏下常见字幕带（不共用坐标，只是没定位到时的保守默认）
        band = [int(H * 0.58), int(H * 0.86)]
        print("WARN: 未定位到字幕带，使用兜底默认（建议人工复核）")
    # 字幕中心：用字幕文字框的中位数，不能用 band 中点 —— band 下沿常被画面里的
    # 水印/角标拉开，会把字幕叠到原中文字幕下方。
    # 字幕中心：取出现次数最多的字幕簇的中心。不能用全体中位数 —— 画面下方
    # 的水印/角标也会被归进 dyn_lower，把中心整体拉下去。
    if dyn_lower:
        main = max(dyn_lower, key=lambda c: c["occ"])
        sub_cy = int((main["bbox"][1] + main["bbox"][3]) / 2)
    elif band:
        sub_cy = int((band[0] + band[1]) / 2)
    else:
        sub_cy = int(H * 0.77)
    sub_center = [W // 2, sub_cy]

    # 片尾卡：最后 25% 才出现的贴片单独标记
    end_start = int(n * 0.75)
    for o in overlays:
        o["is_endcard"] = o["first_frame"] >= end_start

    layout = dict(video=dict(width=W, height=H, fps=fps, frames=n, duration=info["duration"],
                             orientation="portrait" if H >= W else "landscape"),
                  band=band, subtitle_center=sub_center,
                  overlays=overlays, n_samples=len(picks))
    save_json(a.out, layout)
    print(f"{W}x{H} {fps}fps {n}f samples={len(picks)} band={band} overlays={len(overlays)}")
    for o in overlays:
        print("  OT", o["bbox"], o["text"][:26], f"f{o['first_frame']}-{o['last_frame']}",
              "end" if o["is_endcard"] else "")


if __name__ == "__main__":
    main()
