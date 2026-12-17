# -*- coding: utf-8 -*-
"""归一化：按源方向转成竖屏 720x1280 / 横屏 1280x720，统一 25fps、SAR 1:1。
音频转 AAC 192k/48k/stereo，保证后续原声版音轨稳定。"""
import argparse, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import probe_video


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=int, default=25)
    a = ap.parse_args()

    info = probe_video(a.src)
    W, H = info["width"], info["height"]
    portrait = H >= W
    TW, TH = (720, 1280) if portrait else (1280, 720)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    # 等比缩放（9:16 / 16:9 源不会变形）；setsar=1 防显示尺寸补偿
    vf = (f"scale={TW}:{TH}:force_original_aspect_ratio=decrease,"
          f"pad={TW}:{TH}:(ow-iw)/2:(oh-ih)/2:color=black,"
          f"setsar=1,fps={a.fps}")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", a.src,
           "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", a.out]
    subprocess.run(cmd, check=True)

    outinfo = probe_video(a.out)
    print(json.dumps(dict(src=f"{W}x{H}@{info['fps']:.3f}", out=f"{TW}x{TH}@{a.fps}",
                          frames=outinfo["frames"], duration=outinfo["duration"],
                          orientation="portrait" if portrait else "landscape",
                          path=a.out), ensure_ascii=False))


if __name__ == "__main__":
    main()
