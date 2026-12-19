# -*- coding: utf-8 -*-
"""批量人声分离：一次加载 demucs 模型，把多条原片音轨拆成 no_vocals（背景音）/vocals（人声）。
配音版用 no_vocals + 目标语言配音，实现"保留 BGM、只替换人声"。
用法：
  python separate.py --pairs-file pairs.txt
  pairs.txt 每行：work_dir<TAB>video_path
输出：每个 work_dir/no_vocals.wav、work_dir/vocals.wav（44100Hz stereo）
"""
import argparse, os, shutil, subprocess, sys, tempfile


def pick_device():
    """优先用独立目录的 CUDA 版 torch（不覆盖全局环境）；不可用则回落 CPU。
    环境变量：TORCH_CUDA=0 强制 CPU，TORCH_CUDA_DIR 指定目录。"""
    td = os.environ.get("TORCH_CUDA_DIR", r"C:/Users/HP/.workbuddy/torch-cu")
    if os.environ.get("TORCH_CUDA", "1") != "0" and os.path.isdir(td):
        if td not in sys.path:
            sys.path.insert(0, td)
    try:
        import torch
        if torch.cuda.is_available():
            print(f"[separate] GPU: {torch.cuda.get_device_name(0)}", flush=True)
            return "cuda"
    except Exception as e:
        print(f"[separate] torch 不可用({type(e).__name__})，回落 CPU", flush=True)
    return "cpu"


def read_pairs(path):
    pairs = []
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line or "\t" not in line:
            continue
        wd, src = line.split("\t", 1)
        pairs.append((wd.strip(), src.strip()))
    return pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs-file", default="", help="每行 work_dir<TAB>video_path")
    ap.add_argument("--work-dir", default="", help="单条模式：输出目录")
    ap.add_argument("--src", default="", help="单条模式：视频路径")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--device", default="auto", help="auto/cuda/cpu")
    a = ap.parse_args()

    if a.pairs_file:
        pairs = read_pairs(a.pairs_file)
    elif a.work_dir and a.src:
        pairs = [(a.work_dir, a.src)]
    else:
        raise SystemExit("需要 --pairs-file 或 --work-dir + --src")

    todo = [(wd, src) for wd, src in pairs
            if not os.path.exists(os.path.join(wd, "no_vocals.wav"))]
    print(f"待分离 {len(todo)}/{len(pairs)} 条")
    if not todo:
        return

    dev = a.device if a.device != "auto" else pick_device()
    from demucs.separate import main as demucs_main
    with tempfile.TemporaryDirectory(prefix="demucs_") as tmp:
        wavs = []
        stems = []
        for i, (wd, src) in enumerate(todo):
            os.makedirs(wd, exist_ok=True)
            wav = os.path.join(tmp, f"t{i:03d}.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn",
                            "-ac", "2", "-ar", "44100", wav], check=True)
            wavs.append(wav)
            stems.append((f"t{i:03d}", wd))

        opts = ["--two-stems=vocals", "-n", "htdemucs", "--out", tmp,
                "-j", str(a.jobs), "--device", dev] + wavs
        demucs_main(opts)

        base = os.path.join(tmp, "htdemucs")
        for stem, wd in stems:
            src_dir = os.path.join(base, stem)
            for name in ("no_vocals.wav", "vocals.wav"):
                s = os.path.join(src_dir, name)
                if os.path.exists(s):
                    shutil.copy2(s, os.path.join(wd, name))
            print("SEPARATED", wd)


if __name__ == "__main__":
    main()
