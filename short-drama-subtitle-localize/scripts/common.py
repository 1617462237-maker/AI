# -*- coding: utf-8 -*-
"""公共工具：配置/语种/ffmpeg/音频"""
import json, os, subprocess, wave
import numpy as np

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG_FILE = os.path.join(SKILL_DIR, "config", "languages.json")
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def lang_profile(lang):
    profiles = load_json(LANG_FILE)
    if lang not in profiles:
        raise SystemExit(f"语种 {lang} 未在 languages.json 中，请先添加配置")
    return profiles[lang]


def resolve_voice(spec, profile, gender=None):
    """spec 可为 male/female/具体音色名/None"""
    if spec and spec in profile["voices"]:
        return profile["voices"][spec]
    if spec:
        return spec
    if gender and gender in profile["voices"]:
        return profile["voices"][gender]
    return profile["voices"]["female"]


def probe_video(path):
    out = subprocess.check_output([
        FFPROBE, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames,duration,sample_aspect_ratio",
        "-of", "json", path]).decode()
    st = json.loads(out)["streams"][0]
    fps = float(st["r_frame_rate"].split("/")[0]) / float(st["r_frame_rate"].split("/")[1]) if "/" in st["r_frame_rate"] else float(st["r_frame_rate"])
    return dict(width=int(st["width"]), height=int(st["height"]), fps=fps,
                frames=int(st.get("nb_frames", 0)), duration=float(st["duration"]),
                sar=st.get("sample_aspect_ratio") or "1:1")


def extract_wav(src, dst, sr=16000, ch=1):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", src, "-vn", "-ac", str(ch),
                    "-ar", str(sr), dst], check=True)


def read_wav_mono(path, sr=48000):
    w = wave.open(path, "rb")
    assert w.getframerate() == sr and w.getnchannels() == 1 and w.getsampwidth() == 2, \
        f"wav 格式不符: {path} ({w.getframerate()}Hz/{w.getnchannels()}ch/{w.getsampwidth()}B)"
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    w.close()
    return x


def write_wav_mono(path, x, sr=48000):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    w = wave.open(path, "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    w.close()


def trim_silence(src, dst, sr=48000, thr="-45dB"):
    af = (f"silenceremove=start_periods=1:start_silence=0.02:start_threshold={thr},"
          f"areverse,silenceremove=start_periods=1:start_silence=0.04:start_threshold={thr},areverse")
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", src, "-af", af, "-ar", str(sr),
                    "-ac", "1", "-c:a", "pcm_s16le", dst], check=True)


def wav_duration(path):
    out = subprocess.check_output([FFPROBE, "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", path]).decode().strip()
    return float(out)


def ramp(n):
    return (np.arange(n, dtype=np.float32) + 1) / (n + 1)


def region_mask(H, W, x0, x1, y0, y1, feather=0):
    """矩形打码蒙版；feather>0 时四边渐变（字幕带用），0 时实心（贴片用）"""
    m = np.zeros((H, W), dtype=np.float32)
    wx = np.ones(x1 - x0, dtype=np.float32); wy = np.ones(y1 - y0, dtype=np.float32)
    if feather > 0:
        f = min(feather, (x1 - x0) // 2, (y1 - y0) // 2)
        if f > 0:
            wx[:f] = ramp(f); wx[-f:] = ramp(f)[::-1]
            wy[:f] = ramp(f); wy[-f:] = ramp(f)[::-1]
    m[y0:y1, x0:x1] = wy[:, None] * wx[None, :]
    return m


_OCR_SINGLETON = None
_DLL_HANDLES = []   # add_dll_directory 返回句柄必须持有，否则被 GC 回收后 DLL 搜索路径失效


def get_ocr():
    """统一 OCR 初始化：优先加载 GPU 版 onnxruntime（装在独立目录，不覆盖全局包）。
    设置环境变量 RAPIDOCR_GPU=0 可强制回落 CPU；RAPIDOCR_GPU_DIR 可指定目录。"""
    global _OCR_SINGLETON
    if _OCR_SINGLETON is not None:
        return _OCR_SINGLETON
    import sys
    gpu_dir = os.environ.get("RAPIDOCR_GPU_DIR", r"C:/Users/HP/.workbuddy/python-gpu122")
    if os.environ.get("RAPIDOCR_GPU", "1") != "0" and os.path.isdir(gpu_dir):
        if gpu_dir not in sys.path:
            sys.path.insert(0, gpu_dir)
        nv = os.path.join(gpu_dir, "nvidia")
        # torch 的 CUDA wheel 自带 cublasLt/cudnn（版本与 onnxruntime-gpu 1.22 匹配），
        # 比 nvidia-*-cu12 那套更可靠：后者装的 cublasLt 12.9 太新，onnxruntime 加载失败。
        tl = os.environ.get("TORCH_CUDA_DIR", r"C:/Users/HP/.workbuddy/torch-cu")
        _pre = os.path.join(tl, "torch", "lib")
        if os.path.isdir(_pre):
            nv_pre = [_pre]
        else:
            nv_pre = []
        nv_paths = list(nv_pre)
        if os.path.isdir(nv):
            for sub in os.listdir(nv):
                for d in ("bin", "lib"):
                    p = os.path.join(nv, sub, d)
                    if os.path.isdir(p):
                        nv_paths.append(p)
                        try:
                            _DLL_HANDLES.append(os.add_dll_directory(p))
                        except Exception:
                            pass
        # add_dll_directory 偶发失效（cublasLt64_12.dll 找不到），
        # 同时把目录塞进 PATH，Windows 的 loader 两条路都查
        if nv_paths and not os.environ.get("_ORT_NV_PATH_SET"):
            os.environ["PATH"] = os.pathsep.join(nv_paths) + os.pathsep + os.environ.get("PATH", "")
            os.environ["_ORT_NV_PATH_SET"] = "1"
    from rapidocr_onnxruntime import RapidOCR
    _OCR_SINGLETON = RapidOCR()
    return _OCR_SINGLETON
