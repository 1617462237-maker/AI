# -*- coding: utf-8 -*-
"""探测源视频：字幕分段、固定贴片、片尾卡切点、音高/音色提示、ASR 参考"""
import argparse, difflib, os, subprocess, sys
import cv2, numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import probe_video, extract_wav, save_json

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None

WHISPER = r"C:/Users/HP/whispercpp/Release/whisper-cli.exe"
MODEL = r"C:/Users/HP/whispercpp/ggml-small.bin"


def norm_text(s):
    return "".join(ch for ch in s if not ch.isspace())


def sim(a, b):
    return difflib.SequenceMatcher(None, norm_text(a), norm_text(b)).ratio()


def iou(a, b):
    x0 = max(a[0], b[0]); y0 = max(a[1], b[1]); x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    ua = (a[2]-a[0])*(a[3]-a[1]); ub = (b[2]-b[0])*(b[3]-b[1])
    return inter / max(ua + ub - inter, 1)


def read_frames(path):
    cap = cv2.VideoCapture(path)
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    return frames


def ocr_frame(ocr, fr, y0=0, y1=None):
    if y1 is None:
        y1 = fr.shape[0]
    crop = fr[y0:y1, :]
    scale = 2 if crop.shape[1] <= 720 else 1
    c = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    res, _ = ocr(c)
    out = []
    for bx, txt, sc in (res or []):
        if float(sc) < 0.5:
            continue
        box = [int(min(p[0] for p in bx)/scale), int(min(p[1] for p in bx)/scale + y0),
               int(max(p[0] for p in bx)/scale), int(max(p[1] for p in bx)/scale + y0)]
        out.append(dict(box=box, text=txt, score=round(float(sc), 2)))
    return out


def cluster_boxes(items, min_frames_ratio=0.05):
    """把跨帧同位置的文字聚类成固定贴片"""
    clusters = []
    for fi, it in items:
        placed = False
        for c in clusters:
            if (iou(it["box"], c["box_ref"]) > 0.45 and sim(it["text"], c["text_ref"]) > 0.62) or sim(it["text"], c["text_ref"]) > 0.9:
                c["frames"].append(fi)
                c["texts"].append(it["text"])
                c["box_ref"] = it["box"] if it["score"] > c["score_ref"] else c["box_ref"]
                if it["score"] > c["score_ref"]:
                    c["text_ref"] = it["text"]; c["score_ref"] = it["score"]
                bx = c["box_ref"]
                c["union"] = [min(c["union"][0], bx[0]), min(c["union"][1], bx[1]),
                              max(c["union"][2], bx[2]), max(c["union"][3], bx[3])]
                placed = True
                break
        if not placed:
            clusters.append(dict(box_ref=it["box"], union=list(it["box"]),
                                 text_ref=it["text"], texts=[it["text"]],
                                 score_ref=it["score"], frames=[fi]))
    out = []
    total = max(1, max(fi for fi, _ in items) + 1)
    for c in clusters:
        if len(c["frames"]) < max(3, total * min_frames_ratio):
            continue
        texts = c["texts"]
        best = max(set(texts), key=texts.count)
        out.append(dict(bbox=c["union"], text=best, first_frame=min(c["frames"]),
                        last_frame=max(c["frames"]), occurrences=len(c["frames"])))
    return sorted(out, key=lambda c: -c["occurrences"])


def detect_segments(ocr_items, overlay_clusters, H, fps):
    """字幕带（画面 50%-92% 高度、非固定贴片）内按 OCR 文本变化切段"""
    overlay_boxes = [c["bbox"] for c in overlay_clusters]
    def is_overlay(box):
        return any(iou(box, ob) > 0.4 for ob in overlay_boxes)
    events = []
    for fi, items in ocr_items:
        for it in items:
            b = it["box"]
            cy = (b[1] + b[3]) / 2
            if 0.50 * H <= cy <= 0.92 * H and not is_overlay(b):
                events.append((fi, it))
    # 按帧聚合：一帧多行字幕合并
    by_frame = {}
    for fi, it in events:
        by_frame.setdefault(fi, []).append(it)
    segs = []
    cur = None
    for fi in sorted(by_frame):
        items = sorted(by_frame[fi], key=lambda x: x["box"][0])
        txt = "".join(i["text"] for i in items)
        box = [min(i["box"][0] for i in items), min(i["box"][1] for i in items),
               max(i["box"][2] for i in items), max(i["box"][3] for i in items)]
        if cur is None:
            cur = dict(f0=fi, f1=fi, text=txt, bbox=box, texts=[txt], score=max(i["score"] for i in items))
        elif sim(txt, cur["text"]) > 0.72 and abs(box[0]-cur["bbox"][0]) < 40:
            cur["f1"] = fi; cur["texts"].append(txt)
            cur["bbox"] = [min(cur["bbox"][0], box[0]), min(cur["bbox"][1], box[1]),
                           max(cur["bbox"][2], box[2]), max(cur["bbox"][3], box[3])]
        else:
            if cur["f1"] - cur["f0"] >= 2:
                segs.append(cur)
            cur = dict(f0=fi, f1=fi, text=txt, bbox=box, texts=[txt], score=max(i["score"] for i in items))
    if cur and cur["f1"] - cur["f0"] >= 2:
        segs.append(cur)
    return segs



def subtitle_segments_by_mask(frames, ocr_items, overlays, ocr, H, fps):
    """按字幕带白色像素变化切段，每段取中间帧 OCR（比逐帧 OCR 快且能抓到单字字幕）"""
    overlay_boxes = [c["bbox"] for c in overlays]
    ys = []
    for fi, items in ocr_items:
        for it in items:
            b = it["box"]; cy = (b[1]+b[3])/2
            if 0.50*H <= cy <= 0.92*H and not any(iou(b, ob) > 0.4 for ob in overlay_boxes):
                ys.append((b[1], b[3]))
    if ys:
        y0 = max(0, int(np.median([v[0] for v in ys])) - 12)
        y1 = min(H, int(np.median([v[1] for v in ys])) + 12)
    else:
        y0, y1 = int(0.58*H), int(0.84*H)
    masks, counts = [], []
    for fr in frames:
        g = cv2.cvtColor(fr[y0:y1], cv2.COLOR_BGR2GRAY)
        m = (g > 210).astype(np.uint8)
        masks.append(m); counts.append(int(m.sum()))
    def iou_m(a, b):
        u = (a|b).sum(); return float((a&b).sum())/u if u else 1.0
    cuts = [0]
    prev = masks[0]
    for i in range(1, len(masks)):
        if iou_m(prev, masks[i]) < 0.52 and max(counts[i], counts[i-1]) > 150:
            cuts.append(i)
        prev = masks[i]
    cuts.append(len(masks))
    segs = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        mid = (a+b)//2
        if max(counts[a:b]) < 150 or b-a < 3:
            continue
        crop = frames[mid][max(0,y0-8):min(H,y1+8), :]
        c = cv2.resize(crop, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        res, _ = ocr(c)
        items = [it for it in (res or []) if float(it[2]) > 0.4]
        txt = "".join(it[1] for it in sorted(items, key=lambda x: x[0][0][0]))
        if items:
            xs, ys_all = [], []
            for item in items:
                for pt in item[0]:
                    xs.append(pt[0]); ys_all.append(pt[1])
            box = [int(min(xs)/2.5), int(min(ys_all)/2.5+y0-8),
                   int(max(xs)/2.5), int(max(ys_all)/2.5+y0-8)]
        else:
            box = [0, y0, frames[mid].shape[1], y1]
        segs.append(dict(f0=a, f1=b-1, text=txt, bbox=box,
                         time=[round(a/fps,2), round(b/fps,2)], band=[y0,y1],
                         white_px=int(np.median(counts[a:b]))))
    return segs, (y0, y1)

def pitch_hint(wav16k, fps, f0, f1, sr=16000):
    import wave
    w = wave.open(wav16k, "rb")
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)/32768
    w.close()
    a = x[int(f0/fps*sr):int((f1+1)/fps*sr)]
    if len(a) < 1024:
        return None, None
    N, hop = 1024, 256
    vals = []
    for i in range(0, len(a)-N, hop):
        fr = a[i:i+N]
        if float(np.sqrt((fr**2).mean())) < 0.03:
            continue
        fr = fr - fr.mean()
        ac = np.correlate(fr, fr, "full")[N-1:]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        lo, hi = int(sr/400), int(sr/65)
        s = ac[lo:hi]
        k = int(np.argmax(s)) + lo
        if ac[k] > 0.5:
            vals.append(sr/k)
    if not vals:
        return None, None
    f = float(np.median(vals))
    return ("male" if f < 170 else "female"), round(f, 1)


def scene_cuts(frames, fps):
    cuts = []
    prev = cv2.resize(frames[0], (90, 160)).astype(np.float32)
    for i in range(1, len(frames)):
        cur = cv2.resize(frames[i], (90, 160)).astype(np.float32)
        d = float(np.abs(cur - prev).mean())
        if d > 28:
            cuts.append(dict(frame=i, time=round(i/fps, 2), diff=round(d, 1)))
        prev = cur
    return cuts[:40]


def asr_reference(src, out_srt):
    if not (os.path.exists(WHISPER) and os.path.exists(MODEL)):
        return []
    subprocess.run([WHISPER, "-m", MODEL, "-l", "zh", "-f", src, "-osrt", "-of",
                    os.path.splitext(out_srt)[0], "-np"], capture_output=True)
    if not os.path.exists(out_srt):
        return []
    text = open(out_srt, encoding="utf-8", errors="ignore").read()
    items = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) >= 3:
            items.append(dict(time=lines[1], text=" ".join(lines[2:])))
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ocr-step", type=int, default=8)
    ap.add_argument("--no-asr", action="store_true")
    a = ap.parse_args()

    if RapidOCR is None:
        raise SystemExit("需要 rapidocr_onnxruntime，请用本机默认 Python 环境")
    info = probe_video(a.src)
    frames = read_frames(a.src)
    info["frames"] = len(frames)
    info["fps"] = round(info["fps"], 3)
    info["duration"] = round(len(frames)/info["fps"], 3)
    print(f"视频 {info['width']}x{info['height']} {info['fps']}fps {len(frames)}帧 {info['duration']}s")

    ocr = RapidOCR()
    ocr_items = []
    for fi in range(0, len(frames), max(1, a.ocr_step)):
        r = ocr_frame(ocr, frames[fi])
        if r:
            ocr_items.append((fi, r))
    print("OCR 采样帧:", len(ocr_items))
    flat = [(fi, it) for fi, group in ocr_items for it in group]

    overlays = cluster_boxes(flat, min_frames_ratio=0.05)
    H = info["height"]
    segs, band = subtitle_segments_by_mask(frames, ocr_items, overlays, ocr, H, info["fps"])
    print("字幕带 y:", band)
    wav16k_path = os.path.join(os.path.dirname(os.path.abspath(a.out)), "probe_audio16k.wav")
    extract_wav(a.src, wav16k_path)
    for s in segs:
        voice, f0 = pitch_hint(wav16k_path, info["fps"], s["f0"], s["f1"])
        s["voice_hint"] = voice; s["pitch_hz"] = f0
        s.pop("texts", None)
        s["time"] = [round(s["f0"]/info["fps"], 2), round((s["f1"]+1)/info["fps"], 2)]

    asr = []
    if not a.no_asr:
        asr = asr_reference(a.src, os.path.join(os.path.dirname(os.path.abspath(a.out)), "probe_asr.srt"))
        import re
        for sg in segs:
            if sg["text"]:
                continue
            t0, t1 = sg["time"]
            for seg in asr:
                m = re.match(r"(\d+):(\d+):(\d+)[.,](\d+) --> (\d+):(\d+):(\d+)[.,](\d+)", seg["time"])
                if not m: continue
                v = list(map(int, m.groups()))
                a0 = v[0]*3600+v[1]*60+v[2]+v[3]/100; a1 = v[4]*3600+v[5]*60+v[6]+v[7]/100
                if a0 <= t1 and a1 >= t0:
                    sg["text"] = seg["text"]; sg["text_from_asr"] = True
                    break

    result = dict(video=info, segments=segs, overlays=overlays,
                  scene_cuts=scene_cuts(frames, info["fps"]), asr=asr)
    save_json(a.out, result)
    print("字幕段:", len(segs), "固定贴片:", len(overlays), "切场:", len(result["scene_cuts"]))
    for s in segs:
        print(f'  {s["f0"]:4d}-{s["f1"]:<4d} {s["text"]} voice={s.get("voice_hint")} f0={s.get("pitch_hz")}')
    for c in overlays:
        print("  OVERLAY", c["bbox"], c["text"], c["first_frame"], "-", c["last_frame"])


if __name__ == "__main__":
    main()
