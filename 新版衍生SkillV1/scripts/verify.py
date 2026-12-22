# -*- coding: utf-8 -*-
"""交付前校验：无残留中文、CTA/字幕位置、时长/音量、配音覆盖"""
import argparse, hashlib, os, subprocess, sys
import cv2, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import get_ocr, load_json, probe_video, lang_profile, extract_wav

# OCR 延迟到 get_ocr() 内 import（需先注入 GPU 版 onnxruntime 路径）
RapidOCR = True

WHISPER = r"C:/Users/HP/whispercpp/Release/whisper-cli.exe"
MODEL = r"C:/Users/HP/whispercpp/ggml-small.bin"


def sample_idx(total, step=12):
    """抽样帧号：均匀 + 末尾 10 帧（片尾卡易漏）"""
    return sorted(set(list(range(0, total, step)) + list(range(max(0, total - 10), total))))


def read_frame(cap, idx):
    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
    ok, fr = cap.read()
    return fr if ok else None


def sample_frames(path, step=12):
    """兼容旧接口：只取抽样帧（不整条读进内存）"""
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    idxs = sample_idx(total, step)
    frames = []
    for i in idxs:
        f = read_frame(cap, i)
        frames.append(f if f is not None else np.zeros((2, 2, 3), dtype=np.uint8))
    cap.release()
    return frames, idxs


def confirm_text(frame, box, ocr, pad=6):
    """对检出框放大二次 OCR + 清晰度过滤，排除打码模糊边缘被误判成文字。
    返回 True 表示确认为真文字。"""
    H, W = frame.shape[:2]
    x0 = max(0, box[0] - pad); y0 = max(0, box[1] - pad)
    x1 = min(W, box[2] + pad); y1 = min(H, box[3] + pad)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return False
    crop = frame[y0:y1, x0:x1]
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    # 模糊/平坦区域（打码残影、纯色块）边缘能量低
    if cv2.Laplacian(g, cv2.CV_64F).var() < 80:
        return False
    for sc in (2.0, 4.0):
        c = cv2.resize(crop, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        res, _ = ocr(c)
        if res and any(float(it[2]) > 0.5 for it in res):
            return True
    return False


def check_video(path, cfg, label, step=12):
    ocr = get_ocr() if RapidOCR else None
    frames, idxs = sample_frames(path, step=step)
    info = probe_video(path)
    sub_c = cfg.get("subtitle", {}).get("style", {}).get("center", [360, 842])
    cta_c = cfg.get("cta", {}).get("style", {}).get("center", [360, 53])
    bad = []
    for fi, fr in zip(idxs, frames):
        res, _ = ocr(fr)
        for bx, t, sc in (res or []):
            if float(sc) < 0.42:
                continue
            box = [int(min(p[0] for p in bx)), int(min(p[1] for p in bx)),
                   int(max(p[0] for p in bx)), int(max(p[1] for p in bx))]
            cy = (box[1] + box[3]) / 2
            cx = (box[0] + box[2]) / 2
            if abs(cy - sub_c[1]) < 75 or (cfg.get("cta", {}).get("enabled", True) and abs(cy - cta_c[1]) < 60 and abs(cx - cta_c[0]) < 250):
                continue
            # 二次确认：打码模糊边缘会被 OCR 认成乱码，放大后无法复现则丢弃
            if not confirm_text(fr, box, ocr):
                continue
            bad.append((fi, t, box))
    print(f"[{label}] {info['width']}x{info['height']} {info['frames']}帧 {info['duration']}s; "
          f"OCR 抽样 {len(idxs)} 帧; 非字幕/CTA 文字检出 {len(bad)} 处")
    for b in bad[:10]:
        print("   ", b)
    return info, bad


def loudness(path, label):
    p = subprocess.run(["ffmpeg", "-i", path, "-af", "volumedetect", "-vn", "-f", "null", "-"],
                       capture_output=True, text=True)
    lines = [l.strip() for l in p.stderr.splitlines() if "mean_volume:" in l or "max_volume:" in l]
    print(f"[{label}] 音量:", "; ".join(lines))


def audio_md5(path):
    out = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a",
                                   "-c", "copy", "-f", "md5", "-"], stderr=subprocess.DEVNULL).decode()
    return out.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--dubbed", required=True)
    ap.add_argument("--original", required=True)
    ap.add_argument("--no-whisper", action="store_true", help="跳过 whisper 抽听（批量提速）")
    ap.add_argument("--step", type=int, default=12, help="OCR 抽样间隔帧")
    a = ap.parse_args()
    cfg = load_json(a.config)

    # 第零关：质量硬闸（2026-12-19 事故后新增，任一不过直接判失败）
    # ① 台词里不得混入全片声明/贴片文本（"本故事纯属虚构 内容由AI生成…" 被当台词配音）
    BAN_CLAIM = ("本故事纯属虚构", "内容由AI生成", "热门短剧", "请勿模仿", "剧情虚构", "如有雷同")
    _bad_txt = [l.get("zh") or l.get("text", "") for l in cfg.get("lines", [])
                if any(k in (l.get("zh") or l.get("text", "")) for k in BAN_CLAIM)]
    if _bad_txt:
        print(f"[失败] 台词混入声明/贴片文本 {len(_bad_txt)} 句: {_bad_txt[:2]}")
        sys.exit(1)
    # ② 配音排布不得重叠、不得越出片长（声音叠加事故）
    _sched_path = os.path.join(os.path.dirname(os.path.abspath(a.config)), "schedule_dubbed.json")
    if os.path.exists(_sched_path):
        _sched = sorted(load_json(_sched_path).get("sched", []), key=lambda x: x.get("start", 0))
        _dur_v = probe_video(a.dubbed)["duration"] if os.path.exists(a.dubbed) else cfg.get("total_frames", 0) / 25.0
        _ov = []
        for _i in range(len(_sched) - 1):
            _e = _sched[_i].get("end", 0)
            if _e > _sched[_i + 1].get("start", 0) + 0.06:
                _ov.append((_sched[_i].get("key"), round(_e - _sched[_i + 1]["start"], 2)))
        if _ov:
            print(f"[失败] 配音排布重叠 {len(_ov)} 处: {_ov[:3]}")
            sys.exit(1)
        if _sched and _sched[-1].get("end", 0) > _dur_v + 0.30:
            print(f"[失败] 末句配音结束 {_sched[-1]['end']:.2f}s 超出片长 {_dur_v:.2f}s（会被裁掉）")
            sys.exit(1)
        if any(it.get("start", 0) >= _dur_v for it in _sched):
            print("[失败] 存在起始时间超出片长的配音句（完全没声）")
            sys.exit(1)
        # ③ 配音对位（2026-12-19 接入；与 check_alignment.py 同口径）：
        #    开口偏差 ≤0.12s；收声 ≤0.25s，或借空档（不压下一句开口 0.03s 内）算通过
        if _sched and "orig_start" in _sched[0]:
            _af = []
            for _i, _s in enumerate(_sched):
                _se = _s["start"] - _s["orig_start"]
                _ee = _s["end"] - _s["orig_end"]
                _ns = _sched[_i + 1]["start"] if _i + 1 < len(_sched) else 1e9
                _borrow = _s["end"] <= _ns - 0.03 + 0.02   # 20ms 容差：25fps 帧粒度舍入
                if abs(_se) > 0.12 or not (_ee <= 0.25 or _borrow):
                    _af.append((_s.get("key"), round(_se, 2), round(_ee, 2)))
            if _af:
                print(f"[失败] 配音对位超限 {len(_af)} 句（开口偏>0.12s 或 收声越界且压下一句）: {_af[:4]}")
                sys.exit(1)
            print(f"[对位] {len(_sched)} 句全部通过（开口≤0.12s，收声≤0.25s 或借空档）")

    # 第一关：尺寸硬校验。尺寸不对后面全白做，所以放在最前。
    for path, label in [(a.dubbed, "配音版"), (a.original, "原声版")]:
        if not os.path.exists(path):
            raise SystemExit(f"缺少成片: {path}")
        pre = probe_video(path)
        if (pre["width"], pre["height"]) not in ((720, 1280), (1280, 720)):
            print(f"[失败] {label} 尺寸 {pre['width']}x{pre['height']} 不符合规格（竖屏 720x1280 / 横屏 1280x720）")
            sys.exit(1)
        if pre.get("sar", "1:1") not in ("1:1", "0:1"):
            print(f"[失败] {label} SAR={pre['sar']}，必须 1:1（否则播放器显示尺寸会歪）")
            sys.exit(1)
        print(f"[{label}] 尺寸 {pre['width']}x{pre['height']} SAR={pre.get('sar', '1:1')} ✅")
    src_md5 = audio_md5(cfg["src"])
    orig_md5 = audio_md5(a.original)
    dub_md5 = audio_md5(a.dubbed)
    print(f"[音轨核对] 源片={src_md5}")
    print(f"[音轨核对] 原声版={orig_md5} {'✅ 与源片一致（原语言配音）' if orig_md5 == src_md5 else '❌ 不一致！'}")
    print(f"[音轨核对] 配音版={dub_md5} {'✅ 已换成目标语言配音' if dub_md5 != src_md5 else '❌ 未换音轨！'}")
    def pcm_md5(path, seconds):
        out = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-t", f"{seconds:.3f}",
                                       "-vn", "-ac", "1", "-ar", "16000", "-f", "md5", "-"],
                                      stderr=subprocess.DEVNULL).decode().strip()
        return out

    orig_ok = orig_md5 == src_md5
    if not orig_ok:
        # 归一化视频音轨可能比视频时长略长，成片按 -t 裁到视频时长；比对前 90% 解码 PCM
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                             "-of", "csv=p=0", a.original]).decode().strip())
        orig_ok = pcm_md5(cfg["src"], max(1.0, dur - 1.0)) == pcm_md5(a.original, max(1.0, dur - 1.0))
        print(f"[音轨核对] 原声版前段PCM一致（尾部按视频时长裁剪）: {orig_ok}")
    # 无对白素材（lines 为空）：两版都保留源音轨是设计行为，不要求配音版音轨与源不同
    _has_lines = bool(cfg.get("lines"))
    if not orig_ok or (_has_lines and dub_md5 == src_md5):
        print("[失败] 音轨版本不符合要求")
        sys.exit(1)
    if not _has_lines:
        print("[音轨核对] 无对白素材：两版均保留源音轨（按设计）")
    for path, label in [(a.dubbed, "配音版"), (a.original, "原声版")]:
        info, bad = check_video(path, cfg, label, step=a.step)
        loudness(path, label)
        if bad:
            print(f"[失败] {label} 存在未打码文字，请补 blur_regions 后重导")
            sys.exit(1)
    if cfg.get("cta", {}).get("enabled", True):
        frames, _ = sample_frames(a.dubbed, step=100)
        hsv = cv2.cvtColor(frames[0], cv2.COLOR_BGR2HSV)
        ys, xs = np.where(cv2.inRange(hsv, (18, 110, 170), (35, 255, 255)) > 0)
        if len(xs):
            print("CTA 黄字包围盒(首帧):", (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())))
    # 渲染层检查（layers/meta.json，2026-12-19 新增）：
    # CTA 被截断（加"…"丢字）直接判失败；字幕截断只提示（44px 固定字号下允许截断，但要可见）
    _meta_p = os.path.join(os.path.dirname(os.path.abspath(a.config)), "layers", "meta.json")
    if os.path.exists(_meta_p):
        try:
            _m = load_json(_meta_p)
            _cta = (_m.get("meta") or {}).get("cta") or {}
            if _cta.get("truncated"):
                print(f"[失败] CTA 被截断成省略号，文案丢字: {_cta.get('text', '')[:60]}")
                sys.exit(1)
            _st = [s.get("key") for s in _m.get("sched", []) if s.get("truncated")]
            if _st:
                print(f"[提示] 字幕被截断加… {len(_st)} 句: {_st}")
        except SystemExit:
            raise
        except Exception as _e:
            print(f"[警告] 读取 layers/meta.json 失败: {type(_e).__name__}: {_e}")
    if os.path.exists(WHISPER) and os.path.exists(MODEL) and not a.no_whisper:
        prof = lang_profile(cfg["lang"])
        import tempfile
        wav = os.path.join(tempfile.gettempdir(), f"_sd_check_audio_{os.getpid()}.wav")
        extract_wav(a.dubbed, wav)
        p = subprocess.run([WHISPER, "-m", MODEL, "-l", prof["whisper_lang"], "-f", wav, "-np"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout = p.stdout.decode("utf-8", errors="ignore")
        segs = [l for l in stdout.splitlines() if l.strip().startswith("[00:")]
        print(f"[配音版 whisper-{prof['whisper_lang']}] 识别 {len(segs)} 段")
        for s in segs[-3:]:
            print("   ", s.strip())
        try:
            os.remove(wav)
        except Exception:
            pass
        if cfg.get("lines") and not segs:
            print("[失败] whisper 回听没有识别到任何台词（疑似没声音/音轨不对）")
            sys.exit(1)
    print("校验完成")


if __name__ == "__main__":
    main()
