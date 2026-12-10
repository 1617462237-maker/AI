#!/usr/bin/env python3
"""
fix_color_luma.py -- 调色亮度核验与闭环修正

对导出目录里所有含「智能调色」的成品，用原片全片逐帧平均亮度做基准，
实测成品亮度变化；超出阈值(|变化| > --limit)的按实际偏差反向调整 eq brightness
后重新编码，最多 --max-rounds 轮，直到达标。

为什么需要实测闭环: eq 的 brightness/contrast/gamma 对亮度是复合非线性作用,
公式估算会有几个百分点误差; 缩放/裁剪/掐头去尾本身也会改变画面构成。直接测成品
再反向补偿, 一轮基本收敛到 ±1%。

用法:
  python fix_color_luma.py <导出目录>                # 默认阈值 9%, 最多 3 轮
  python fix_color_luma.py <导出目录> --limit 0.08 --max-rounds 2
  python fix_color_luma.py <导出目录> --dry-run      # 只体检不重编码

依赖: 同目录 video_fission.py (build_command / probe / EFFECT_CN)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from video_fission import EFFECT_CN, build_command, probe  # noqa: E402

EN = {v: k for k, v in EFFECT_CN.items()}
COLOR_CN = "智能调色"


def luma_full(path: Path) -> float:
    """全片逐帧 YAVG 均值(0~255)。必须全片: 前 N 帧或降采样都会因亮度波动误判。"""
    cp = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "info", "-i", str(path),
         "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
         "-f", "null", "-"],
        capture_output=True, text=True, errors="ignore",
    )
    vals = [float(v) for v in re.findall(r"YAVG=([0-9.]+)", cp.stdout or "")]
    return sum(vals) / len(vals) if vals else 0.0


def main() -> int:
    ap = argparse.ArgumentParser(description="调色亮度核验与闭环修正")
    ap.add_argument("export_dir", help="导出目录(含 fission_manifest.json)")
    ap.add_argument("--limit", type=float, default=0.09,
                    help="允许的亮度相对变化上限(默认 0.09, 用户红线 0.10)")
    ap.add_argument("--max-rounds", type=int, default=3, help="最多重编码轮数(默认 3)")
    ap.add_argument("--dry-run", action="store_true", help="只体检, 不重编码")
    ap.add_argument("--crf", type=int, default=23)
    ap.add_argument("--preset", default="veryfast")
    args = ap.parse_args()

    export = Path(args.export_dir)
    man_path = export / "fission_manifest.json"
    if not man_path.exists():
        print(f"[错误] 找不到清单: {man_path}", file=sys.stderr)
        return 2
    man = json.loads(man_path.read_text(encoding="utf-8"))
    root = export.parent  # 清单里源路径相对 cwd(pipeline 运行时), 这里按导出目录上一级兜底

    idx = {}
    for src, recs in man.items():
        for r in recs:
            if "status" not in r and COLOR_CN in r.get("effects", []):
                idx[Path(r["output"]).name] = (src, r)

    if not idx:
        print("没有含调色的成品, 无需处理")
        return 0
    print(f"待核验含调色成品 {len(idx)} 条, 阈值 ±{args.limit*100:.0f}%")

    luma_cache: dict[str, float] = {}
    checked = over = fixed = failed = 0
    for name, (src, rec) in idx.items():
        sp = Path(src)
        if not sp.is_absolute():
            sp = root / sp
            if not sp.exists():
                sp = Path(src)
        hits = list(export.rglob(name))
        if not hits or not sp.exists():
            print(f"[跳过] 找不到文件: {name}")
            continue
        dst = hits[0]
        if str(sp) not in luma_cache:
            luma_cache[str(sp)] = luma_full(sp)
        l_src = luma_cache[str(sp)]
        if l_src <= 1:
            print(f"[跳过] 原片亮度过低无法判定: {name}")
            continue
        checked += 1
        p = dict(rec["params"])
        effs = [EN[e] for e in rec["effects"]]
        info = None
        ok = False
        for rnd in range(1, args.max_rounds + 1):
            delta = luma_full(dst) / l_src - 1
            if abs(delta) <= args.limit:
                ok = True
                break
            over += 1
            if args.dry_run:
                break
            if info is None:
                info = probe(sp)
            p["brightness"] = round(p.get("brightness", 0.0) - (delta * l_src) / 255.0, 4)
            subprocess.run(build_command(sp, dst, {"effects": effs, "params": p},
                                         info, args.crf, args.preset),
                           capture_output=True)
        if not ok and not args.dry_run:
            final = luma_full(dst) / l_src - 1
            if abs(final) <= args.limit:
                ok = True
        if ok:
            fixed += 1
            rec["params"] = p
        else:
            failed += 1
            print(f"[未达标] {name} 变化 {(luma_full(dst)/l_src-1)*100:+.1f}%")

    if not args.dry_run:
        man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n核验 {checked} 条, 超限 {over} 次, 达标 {fixed} 条, 未达标 {failed} 条")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
