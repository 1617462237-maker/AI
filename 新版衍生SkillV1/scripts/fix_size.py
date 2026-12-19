# -*- coding: utf-8 -*-
"""尺寸修正：把不合规的成片统一成竖屏 720x1280 / 横屏 1280x720。

用途：历史批次或外部来的成片尺寸不统一时，批量缩放并原地替换。
规则（与 normalize.py 一致）：等比缩放 + pad 黑边（不拉伸）、setsar=1、
方向按源判断（H>=W 走竖屏）。音轨直接 copy，不重编码音频。

安全策略：默认先把原文件备份到 <目录>/_size_backup/，校验通过后覆盖原文件。
加 --dry-run 只列清单不动文件。

用法：
  python fix_size.py --src "C:/某目录" --dry-run        # 只看哪些不合规
  python fix_size.py --src "C:/某目录"                  # 修正（自动备份）
  python fix_size.py --src a.mp4 b.mp4 --crf 18         # 指定文件
"""
import argparse, os, shutil, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import probe_video

SPEC = ((720, 1280), (1280, 720))
BACKUP_DIR = "_size_backup"


def collect(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _dirs, names in os.walk(p):
                if BACKUP_DIR in root:
                    continue
                for n in sorted(names):
                    if n.lower().endswith(".mp4"):
                        files.append(os.path.join(root, n))
        elif os.path.isfile(p) and p.lower().endswith(".mp4"):
            files.append(p)
    return files


def fix_one(path, crf, preset, dry):
    info = probe_video(path)
    wh = (info["width"], info["height"])
    name = os.path.basename(path)
    if wh in SPEC:
        return "ok", wh, name
    W, H = wh
    portrait = H >= W
    TW, TH = (720, 1280) if portrait else (1280, 720)
    scale_up = TW / W if portrait else TH / H
    note = f"{W}x{H} -> {TW}x{TH}" + (f" (放大 {scale_up:.2f}x，源片本身分辨率低，会变糊)" if scale_up > 1.6 else "")
    if dry:
        return note, wh, name

    d = os.path.dirname(os.path.abspath(path))
    bk = os.path.join(d, BACKUP_DIR)
    os.makedirs(bk, exist_ok=True)
    tmp = os.path.join(d, f"__fix__{name}")
    vf = (f"setsar=1,scale={TW}:{TH}:force_original_aspect_ratio=decrease,"
          f"pad={TW}:{TH}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", vf,
           "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
           "-c:a", "copy", "-movflags", "+faststart", tmp]
    try:
        subprocess.run(cmd, check=True)
        out = probe_video(tmp)
        if (out["width"], out["height"]) != (TW, TH):
            raise RuntimeError(f"输出尺寸异常 {out['width']}x{out['height']}")
        if out.get("sar", "1:1") not in ("1:1", "0:1"):
            raise RuntimeError(f"输出 SAR 异常 {out['sar']}")
        shutil.copy2(path, os.path.join(bk, name))
        os.replace(tmp, path)
        return note + " ✅", wh, name
    except Exception as e:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
        return f"失败: {type(e).__name__}: {str(e)[:80]}", wh, name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", nargs="+", required=True, help="文件或目录（目录会递归扫 mp4）")
    ap.add_argument("--crf", type=int, default=17)
    ap.add_argument("--preset", default="medium")
    ap.add_argument("--dry-run", action="store_true", help="只列不合规清单，不动文件")
    a = ap.parse_args()

    files = collect(a.src)
    if not files:
        raise SystemExit("没有找到 mp4 文件")
    print(f"扫描 {len(files)} 个 mp4", flush=True)
    fixed = skipped = failed = 0
    for f in files:
        state, wh, name = fix_one(f, a.crf, a.preset, a.dry_run)
        if state == "ok":
            skipped += 1
            continue
        if state.startswith("失败"):
            failed += 1
            print(f"  [失败] {name}: {state}", flush=True)
        elif a.dry_run:
            fixed += 1
            print(f"  [待修] {name}: {state}", flush=True)
        else:
            fixed += 1
            print(f"  [已修] {name}: {state}", flush=True)
    verb = "待修" if a.dry_run else "已修"
    print(f"\n合计 {len(files)} 个：合规 {skipped}、{verb} {fixed}、失败 {failed}")
    if not a.dry_run and fixed and not failed:
        print(f"原文件已备份到各目录的 {BACKUP_DIR}/，确认无误后可自行删除")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
