# -*- coding: utf-8 -*-
"""逐帧合成：局部模糊打码 → 顶部 CTA → 目标语言字幕
支持 --variant both 一次解码同时输出配音版和原声版。
v3：只处理 layout 标记的矩形区域（字幕带+贴片），画面其余部分直通；
    局部下采样模糊 + uint8 合成 + ROI 叠加文字层。"""
import argparse, os, subprocess, sys
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, probe_video, region_mask


def load_layer(path):
    # Windows 中文路径下 cv2.imread 会失败，必须用 fromfile + imdecode
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise SystemExit(f"图层不存在或解码失败: {path}")
    bgr = img[:, :, :3].astype(np.float32)
    a = img[:, :, 3:4].astype(np.float32) / 255.0
    ys, xs = np.where(img[:, :, 3] > 0)
    if len(xs) == 0:
        roi = (0, 0, 0, 0)
    else:
        roi = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    return dict(bgr=bgr, a=a, roi=roi)


def apply_layer(frame, layer):
    x0, y0, x1, y1 = layer["roi"]
    if x1 <= x0 or y1 <= y0:
        return
    roi = frame[y0:y1, x0:x1].astype(np.float32)
    a = layer["a"][y0:y1, x0:x1]
    bgr = layer["bgr"][y0:y1, x0:x1]
    out = roi * (1 - a) + bgr * a
    frame[y0:y1, x0:x1] = np.clip(out + 0.5, 0, 255).astype(np.uint8)


def start_ffmpeg(cfg, W, H, fps, duration, variant, out, wav):
    if variant == "dubbed":
        if not wav or not os.path.exists(wav):
            raise SystemExit("配音版需要 --wav")
        audio_input, audio_args = wav, ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    else:
        audio_input, audio_args = cfg["src"], ["-c:a", "copy"]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-i", audio_input,
           "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p"] + audio_args + \
          ["-t", f"{duration:.3f}", "-movflags", "+faststart", out]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--schedule-original", default="")
    ap.add_argument("--layers", required=True)
    ap.add_argument("--variant", choices=["dubbed", "original", "both"], required=True)
    ap.add_argument("--wav", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--dubbed-out", default="")
    ap.add_argument("--original-out", default="")
    a = ap.parse_args()

    cfg = load_json(a.config)
    info = probe_video(cfg["src"])
    W, H = int(info["width"]), int(info["height"])
    # 尺寸死规矩：只接受竖屏 720x1280 / 横屏 1280x720。其他尺寸说明 normalized.mp4
    # 是旧批次残留或归一化没跑，必须重跑归一化，不能带病出片。
    if (W, H) not in ((720, 1280), (1280, 720)):
        raise SystemExit(f"源尺寸 {W}x{H} 不合规（只允许 720x1280 / 1280x720），请删除 normalized.mp4 重新归一化")
    fps = info["fps"]
    total_frames = cfg.get("total_frames", info["frames"])
    duration = total_frames / fps
    sigma = float(cfg.get("compose", {}).get("blur_sigma", 24))
    fast = bool(cfg.get("compose", {}).get("fast_blur", True))
    bs = 4 if fast and sigma >= 8 else 1   # 下采样倍数（近似大 sigma 模糊）
    # 局部模糊外扩：按区域自适应，小块只外扩少量，避免小字块被糊成一大团
    pad = max(6, min(18, int(sigma * 0.55)))

    # 每个打码区域保存自身 bbox + bbox 内 alpha（uint8），避免整幅蒙版运算
    masks = []
    for r in cfg["blur_regions"]:
        x0 = max(0, int(r["x0"])); x1 = min(W, int(r["x1"]))
        y0 = max(0, int(r["y0"])); y1 = min(H, int(r["y1"]))
        if x1 <= x0 or y1 <= y0:
            continue
        m = region_mask(H, W, x0, x1, y0, y1, int(r.get("feather", 0)))
        alpha = np.clip(m[y0:y1, x0:x1] * 255.0 + 0.5, 0, 255).astype(np.uint8)
        masks.append((x0, y0, x1, y1, alpha,
                      int(r.get("from", 0)), int(r.get("to", total_frames - 1))))

    meta = load_json(os.path.join(a.layers, "meta.json"))["meta"]
    cta_on = cfg.get("cta", {}).get("enabled", True)
    cta = load_layer(os.path.join(a.layers, "cta.png")) if cta_on else None
    cta_frames = meta.get("cta", {}).get("frames", [0, None]) if cta_on else [0, None]
    layer_cache = {}

    def layer(key):
        if key not in layer_cache:
            layer_cache[key] = load_layer(os.path.join(a.layers, key + ".png"))
        return layer_cache[key]

    states = []
    if a.variant in ("dubbed", "both"):
        states.append(dict(name="dubbed", sched=load_json(a.schedule)["sched"],
                           out=(a.dubbed_out if a.variant == "both" else a.out), wav=a.wav))
    if a.variant in ("original", "both"):
        sp = a.schedule_original if (a.variant == "both" and a.schedule_original) else a.schedule
        states.append(dict(name="original", sched=load_json(sp)["sched"],
                           out=(a.original_out if a.variant == "both" else a.out), wav=""))
    for st in states:
        st["proc"] = start_ffmpeg(cfg, W, H, fps, duration, st["name"], st["out"], st["wav"])
        st["sched"] = sorted(st["sched"], key=lambda s: s["sub_f0"])
        st["ptr"] = 0

    def mask_frame(frame, idx):
        """只对 active 打码区域的并集做模糊+混合，其他像素直通"""
        active = [m for m in masks if m[5] <= idx <= m[6]]
        if not active:
            return frame
        ux0 = min(m[0] for m in active); uy0 = min(m[1] for m in active)
        ux1 = max(m[2] for m in active); uy1 = max(m[3] for m in active)
        alpha = np.zeros((uy1 - uy0, ux1 - ux0), dtype=np.uint8)
        for x0, y0, x1, y1, a8, _, _ in active:
            sub = alpha[y0 - uy0:y1 - uy0, x0 - ux0:x1 - ux0]
            np.maximum(sub, a8, out=sub)
        # 外扩 pad 后局部模糊，避免边界处模糊取样不足
        cx0 = max(0, ux0 - pad); cy0 = max(0, uy0 - pad)
        cx1 = min(W, ux1 + pad); cy1 = min(H, uy1 + pad)
        crop = frame[cy0:cy1, cx0:cx1]
        small = cv2.resize(crop, (max(1, crop.shape[1] // bs), max(1, crop.shape[0] // bs)),
                           interpolation=cv2.INTER_AREA)
        blurred = cv2.GaussianBlur(small, (0, 0), sigmaX=sigma / bs, sigmaY=sigma / bs)
        if bs != 1:
            blurred = cv2.resize(blurred, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_LINEAR)
        a3 = cv2.merge([alpha, alpha, alpha])
        inv3 = cv2.bitwise_not(a3)
        roi = frame[uy0:uy1, ux0:ux1]
        br = blurred[uy0 - cy0:uy1 - cy0, ux0 - cx0:ux1 - cx0]
        frame[uy0:uy1, ux0:ux1] = cv2.add(cv2.multiply(roi, inv3, scale=1.0 / 255.0),
                                          cv2.multiply(br, a3, scale=1.0 / 255.0))
        return frame

    cap = cv2.VideoCapture(cfg["src"])
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok or idx >= total_frames:
            break
        blended = mask_frame(frame, idx) if masks else frame
        for st in states:
            f = blended.copy()
            if cta is not None and cta_frames[0] <= idx and (cta_frames[1] is None or idx <= cta_frames[1]):
                apply_layer(f, cta)
            sched = st["sched"]
            p = st["ptr"]
            while p < len(sched) and sched[p]["sub_f1"] < idx:
                p += 1
            st["ptr"] = p
            if p < len(sched) and sched[p]["sub_f0"] <= idx <= sched[p]["sub_f1"]:
                apply_layer(f, layer(sched[p]["key"]))
            st["proc"].stdin.write(f.tobytes())
        idx += 1
        if idx % 100 == 0:
            print("  frames", idx)
    for st in states:
        st["proc"].stdin.close()
    for st in states:
        rc = st["proc"].wait()
        print(f'[{st["name"]}] 写入 {idx} 帧, ffmpeg rc={rc} -> {st["out"]}')
        if rc != 0:
            sys.exit(rc)


if __name__ == "__main__":
    main()
