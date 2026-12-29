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
UNIFY = HERE / "unify_drama.py"
SPLIT_REGION = HERE / "split_by_region.py"
CLASSIFY = HERE / "classify_by_language.py"


def main() -> int:
    ap = argparse.ArgumentParser(description="视频裂变衍生: 裂变 + 按剧名整理一条龙")
    ap.add_argument("inputs", nargs="+", help="源视频文件或目录")
    ap.add_argument("-o", "--output-dir", required=True, help="导出目录")
    ap.add_argument("-n", "--count", type=int, default=5, help="每条裂变几条(默认5)")
    ap.add_argument("--date-tag", default="", help="命名中的日期段, 如 261209")
    ap.add_argument("--regions", default="国内,国外",
                    help="地区后缀(默认 国内,国外): 每个变体裂一次复制成多份, 末尾加 -国内/-国外; 传空字符串关闭")
    ap.add_argument("--variant-tag", default="视频裂变衍生-SYY", help="命名中的衍生标识段")
    ap.add_argument("--name-style", choices=["standard", "fprefix"], default="standard",
                    help="命名风格: standard=v2.18 默认 / fprefix=v2.19 "
                         "{类型}-{剧名}-{日期}裂变-syy-序号，不含 f-编号（推荐配合 --regions \"\" --no-organize）")
    ap.add_argument("--seed", type=int, default=None, help="随机种子")
    ap.add_argument("--effects", default=None,
                    help="启用的手法, 逗号分隔(默认全部8种, 含调色/噪点/音频重构); "
                         "另可加 hook(开头钩子, 默认不参与, 会改时长)")
    ap.add_argument("--max-effects", type=int, default=3, help="单条最多叠加手法数(默认3)")
    ap.add_argument("--strength", default="normal", choices=["mild", "normal", "strong"])
    ap.add_argument("--jobs", type=int, default=2, help="并行源视频数(默认2)")
    ap.add_argument("--crf", type=int, default=23, help="画质(默认23)")
    ap.add_argument("--no-organize", action="store_true", help="只裂变, 不按剧名整理")
    ap.add_argument("--drama-map", default=None,
                    help="按文件指定剧名的 JSON 映射, 形如 {\"源文件名\": \"剧名\"}; "
                         "用于文件名里没有剧名的素材, 避免生成碎文件夹")
    ap.add_argument("--dry-run", action="store_true", help="只打印命令, 不执行")
    ap.add_argument("--skip-existing", action="store_true",
                    help="断点续跑: 目标已存在且有效则跳过(大批量必用)")
    ap.add_argument("--unify", action="store_true",
                    help="第2.5步: 剧名归并(同剧异名合并、统一中英双语短名、01..N重编号、同步清单); "
                         "只并高置信组, 单语文件夹写到 drama_plan_*.json 留人工确认")
    ap.add_argument("--unify-plan", default=None,
                    help="配合归并: 直接按已确认的 plan.json 执行, 不再自动 scan")
    ap.add_argument("--classify-lang", action="store_true",
                    help="第3步: 按语种(印尼语/泰语/英语…)把成片分进子文件夹, 本地ASR识别")
    ap.add_argument("--lang-default", default=None,
                    help="配合 --classify-lang: 证据不足时的兜底语种, 如 印尼语")
    args = ap.parse_args()

    region_list = [x.strip() for x in (args.regions or "").split(",") if x.strip()]
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 步骤1: 裂变
    cmd = [sys.executable, str(FISSION), *args.inputs, "-o", str(out),
           "-n", str(args.count), "--name-mode", "drama",
           "--date-tag", args.date_tag, "--variant-tag", args.variant_tag,
           "--max-effects", str(args.max_effects), "--strength", args.strength,
           "--jobs", str(args.jobs), "--crf", str(args.crf),
           "--regions", args.regions, "--name-style", args.name_style]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    if args.effects:
        cmd += ["--effects", args.effects]
    if args.drama_map:
        cmd += ["--drama-map", args.drama_map]
    if args.dry_run:
        cmd += ["--dry-run"]
    if args.skip_existing:
        cmd += ["--skip-existing"]
    print("[步骤1/3] 裂变中...")
    cp = subprocess.run(cmd)
    if cp.returncode != 0:
        print("[错误] 裂变失败, 中止", file=sys.stderr)
        return cp.returncode

    # 步骤2: 按剧名整理（不备份）
    if args.no_organize:
        print("[跳过] 按用户参数不整理")
        if not args.classify_lang:
            return 0
    else:
        print("[步骤2/3] 按剧名整理中（不备份）...")
        cmd2 = [sys.executable, str(ORGANIZE), str(out), "--batch-size", "10"]
        if args.dry_run:
            cmd2 += ["--dry-run"]
        cp2 = subprocess.run(cmd2)
        if cp2.returncode != 0:
            print("[错误] 整理失败", file=sys.stderr)
            return cp2.returncode

    # 步骤2.5(可选): 剧名归并
    if args.unify or args.unify_plan:
        print("[步骤2.5] 剧名归并（同剧异名合并 + 双语短名 + 重编号）...")
        plan_path = args.unify_plan
        if not plan_path:
            plan_path = str(out.parent / f"drama_plan_{out.name}.json")
            cmd_u = [sys.executable, str(UNIFY), "scan", str(out), "--json", plan_path]
            cp_u = subprocess.run(cmd_u)
            if cp_u.returncode != 0:
                print("[错误] 归并扫描失败", file=sys.stderr)
                return cp_u.returncode
        cmd_a = [sys.executable, str(UNIFY), "apply", str(out), "--plan", plan_path]
        if not args.dry_run:
            cmd_a.append("--apply")
        cp_a = subprocess.run(cmd_a)
        if cp_a.returncode != 0:
            print("[错误] 归并执行失败（多为目标同名冲突，见上）", file=sys.stderr)
            return cp_a.returncode
        if not args.dry_run:
            subprocess.run([sys.executable, str(UNIFY), "check", str(out)])
            print(f"归并计划留档: {plan_path}")

    # 步骤2.8: 按地区分 国内/国外 子文件夹（仅当 --regions 非空）
    if region_list:
        print("[步骤2.8] 按地区分 国内/国外 子文件夹...")
        cmd_r = [sys.executable, str(SPLIT_REGION), str(out)]
        if args.dry_run:
            cmd_r.append("--dry-run")
        cp_r = subprocess.run(cmd_r)
        if cp_r.returncode != 0:
            print("[错误] 地区分文件夹失败", file=sys.stderr)
            return cp_r.returncode

    # 步骤3(可选): 按语种归档
    if not args.classify_lang:
        print("全部完成。")
        return 0
    print("[步骤3/3] 按语种归档中（本地 ASR 识别）...")
    cmd3 = [sys.executable, str(CLASSIFY), str(out), "--apply", "--recursive"]
    if args.lang_default:
        cmd3 += ["--default-lang", args.lang_default]
    if args.dry_run:  # classify 默认就是只出报告, 去掉 --apply 即可
        cmd3 = [c for c in cmd3 if c != "--apply"]
    cp3 = subprocess.run(cmd3)
    if cp3.returncode != 0:
        print("[错误] 语种归档失败", file=sys.stderr)
        return cp3.returncode
    print("全部完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
