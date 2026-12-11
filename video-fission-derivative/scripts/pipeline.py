#!/usr/bin/env python3
"""
pipeline.py -- 视频裂变衍生一条龙

步骤1: 调用 video_fission.py 对源视频批量裂变（随机手法+随机参数，音画同步）
步骤2: 调用 organize_by_drama.py 按剧名把成品整理进子文件夹（不备份）

用法:
  python pipeline.py <源目录或文件> -o <导出目录> -n 5 \
      --date-tag 261209 --variant-tag "视频裂变衍生-SYY" [--seed 42] [--jobs 4]

整理环节按用户要求不做备份；裂变输出写入新目录，不覆盖源文件。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FISSION = HERE / "video_fission.py"
ORGANIZE = HERE / "organize_by_drama.py"


def main() -> int:
    ap = argparse.ArgumentParser(description="视频裂变衍生: 裂变 + 按剧名整理一条龙")
    ap.add_argument("inputs", nargs="+", help="源视频文件或目录")
    ap.add_argument("-o", "--output-dir", required=True, help="导出目录")
    ap.add_argument("-n", "--count", type=int, default=5, help="每条裂变几条(默认5)")
    ap.add_argument("--date-tag", default="", help="命名中的日期段, 如 261209")
    ap.add_argument("--variant-tag", default="视频裂变衍生-SYY", help="命名中的衍生标识段")
    ap.add_argument("--seed", type=int, default=None, help="随机种子")
    ap.add_argument("--effects", default=None,
                    help="启用的手法, 逗号分隔(默认全部8种, 含调色/噪点/音频重构); "
                         "另可加 hook(开头钩子, 默认不参与, 会改时长)")
    ap.add_argument("--max-effects", type=int, default=3, help="单条最多叠加手法数(默认3)")
    ap.add_argument("--strength", default="normal", choices=["mild", "normal", "strong"])
    ap.add_argument("--jobs", type=int, default=2, help="并行源视频数(默认2)")
    ap.add_argument("--crf", type=int, default=23, help="画质(默认23)")
    ap.add_argument("--no-organize", action="store_true", help="只裂变, 不按剧名整理")
    ap.add_argument("--dry-run", action="store_true", help="只打印命令, 不执行")
    ap.add_argument("--skip-existing", action="store_true",
                    help="断点续跑: 目标已存在且有效则跳过(大批量必用)")
    args = ap.parse_args()

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 步骤1: 裂变
    cmd = [sys.executable, str(FISSION), *args.inputs, "-o", str(out),
           "-n", str(args.count), "--name-mode", "drama",
           "--date-tag", args.date_tag, "--variant-tag", args.variant_tag,
           "--max-effects", str(args.max_effects), "--strength", args.strength,
           "--jobs", str(args.jobs), "--crf", str(args.crf)]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    if args.effects:
        cmd += ["--effects", args.effects]
    if args.dry_run:
        cmd += ["--dry-run"]
    if args.skip_existing:
        cmd += ["--skip-existing"]
    print("[步骤1/2] 裂变中...")
    cp = subprocess.run(cmd)
    if cp.returncode != 0:
        print("[错误] 裂变失败, 中止", file=sys.stderr)
        return cp.returncode

    # 步骤2: 按剧名整理（不备份）
    if args.no_organize:
        print("[跳过] 按用户参数不整理")
        return 0
    print("[步骤2/2] 按剧名整理中（不备份）...")
    cmd2 = [sys.executable, str(ORGANIZE), str(out), "--batch-size", "10"]
    if args.dry_run:
        cmd2 += ["--dry-run"]
    cp2 = subprocess.run(cmd2)
    if cp2.returncode != 0:
        print("[错误] 整理失败", file=sys.stderr)
        return cp2.returncode
    print("全部完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
