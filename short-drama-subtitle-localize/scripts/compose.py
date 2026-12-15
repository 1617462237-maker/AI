# -*- coding: utf-8 -*-
"""逐帧合成：模糊打码 → 顶部 CTA → 目标语言字幕；配音版换音轨，原声版保留原音轨"""
import argparse, os, subprocess, sys
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, probe_video, region_mask


def load_layer(path):
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise SystemExit(f"图层不存在: {path}")
    return img[:, :, :3].astype(np.float32), img[:, :, 3:4].astype(np.float32) / 255.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--layers", required=True)
    ap.add_argument("--variant", choices=["dubbed", "original"], required=True)
    ap.add_argument("--wav", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    cfg = load_json(a.config)
    sched = load_json(a.schedule)["sched"]
    meta = load_json(os.path.join(a.layers, "meta.json"))["meta"]
    info = probe_video(cfg["src"])
    W, H = int(info["width"]), int(info["height"])
    fps = info["fps"]
    total_frames = cfg.get("total_frames", info["frames"])
    duration = total_frames / fps
    sigma = float(cfg.get("compose", {}).get("blur_sigma", 24))

    # 每个打码区域预先生成蒙版，带 from/to 可适配片尾卡换版式
    masks = []
    for r in cfg["blur_regions"]:
        m = region_mask(H, W, int(r["x0"]), int(r["x1"]), int(r["y0"]), int(r["y1"]), int(r.get("feather", 0)))
        masks.append((m, r.get("from", 0), r.get("to", total_frames - 1), r.get("note", "")))

    cta_on = cfg.get("cta", {}).get("enabled", True)
    cta = load_layer(os.path.join(a.layers, "cta.png")) if cta_on else None
    cta_frames = meta.get("cta", {}).get("frames", [0, None]) if cta_on else [0, None]
    subs = {s["key"]: load_layer(os.path.join(a.layers, s["key"] + ".png")) for s in sched}

    if a.variant == "dubbed":
        if not a.wav or not os.path.exists(a.wav):
            raise SystemExit("配音版需要 --wav 指向泰语/目标语言配音轨")
        audio_input, audio_args = a.wav, ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    else:
        audio_input, audio_args = cfg["src"], ["-c:a", "copy"]

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-i", audio_input,
           "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p"] + audio_args + \
          ["-t", f"{duration:.3f}", "-movflags", "+faststart", a.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    cap = cv2.VideoCapture(cfg["src"])
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok or idx >= total_frames:
            break
        f = frame.astype(np.float32)
        blur = cv2.GaussianBlur(frame, (0, 0), sigmaX=sigma, sigmaY=sigma).astype(np.float32)
        combined = np.zeros((H, W), dtype=np.float32)
        for m, f0, f1, note in masks:
            if f0 <= idx <= f1:
                np.maximum(combined, m, out=combined)
        m3 = combined[:, :, None]
        f = f * (1 - m3) + blur * m3
        if cta is not None and (cta_frames[0] <= idx) and (cta_frames[1] is None or idx <= cta_frames[1]):
            bgr, alpha = cta
            f = f * (1 - alpha) + bgr * alpha
        for s in sched:
            if s["sub_f0"] <= idx <= s["sub_f1"]:
                bgr, alpha = subs[s["key"]]
                f = f * (1 - alpha) + bgr * alpha
                break
        proc.stdin.write(np.clip(f + 0.5, 0, 255).astype(np.uint8).tobytes())
        idx += 1
        if idx % 100 == 0:
            print("  frames", idx)
    proc.stdin.close()
    rc = proc.wait()
    print(f"[{a.variant}] 写入 {idx} 帧, ffmpeg rc={rc} -> {a.out}")
    if rc != 0:
        sys.exit(rc)


if __name__ == "__main__":
    main()
