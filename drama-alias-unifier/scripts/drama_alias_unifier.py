#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drama_alias_unifier.py — 无剧名源统一归口（改成一家的剧名 + 平铺汇总 + 01..N 重编号 + 清单同步）

用例:
  1) 源目录还在原处，汇总到一个新目录
     python drama_alias_unifier.py apply "C:/.../261214/裂变素材/印尼" --name 印尼小剧场 \
         --src "C:/.../裂变视频导出/adx扒素材" --src "C:/.../裂变视频导出/drama-3" ...
  2) 目标目录里已经是若干子目录（如 261216/印尼/drama-1208/...），就地平铺
     python drama_alias_unifier.py apply "C:/.../261216/印尼" --name 印尼素材

  默认只预览，加 --apply 才动磁盘。

参数:
  apply OUT --name NAME [--src PATH ...] [--layout flat|region]
        [--manifest PATH] [--keep-empty] [--apply]
  check OUT [--name NAME] [--manifest PATH]

规则:
  - 只改文件名里的「剧名段」，段序照现行规范 类型-手法-剧名-日期-缩写-序号-地区
    （解析/拼接全走 video-fission-derivative/scripts/naming.py 的 parse_stem/build_stem）。
  - 重编号 01..N：同一变体的 国内/国外 共用同一个编号；顺序 = --src 给定顺序 →
    目录内按原编号升序。
  - --layout flat（默认）全部平铺到 OUT 根；--layout region 按 国内/国外 分子目录。
  - 撞名（目标已存在且不是自己）直接中止，不覆盖；两段式移动防互踩。
  - 自动找 fission_manifest.json（OUT 及往上几层）并同步 output 路径，写前留 .bak。
  - 清掉空掉的源子目录（os.rmdir，只删空目录）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}
TMP_PREFIX = ".aliastmp_"

# 复用裂变 skill 的命名实现（唯一来源）
_FISSION_SCRIPTS = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills",
                                "video-fission-derivative", "scripts")
if _FISSION_SCRIPTS not in sys.path:
    sys.path.insert(0, _FISSION_SCRIPTS)
try:
    from naming import parse_stem, build_stem
except Exception as e:  # pragma: no cover
    raise SystemExit(f"[错误] 找不到 naming.py（{_FISSION_SCRIPTS}）: {e}")


def is_video(p: Path) -> bool:
    return p.suffix.lower() in VIDEO_EXTS


def normkey(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def region_sort_key(region: str) -> int:
    return {"国内": 0, "国外": 1}.get(region, 2)


# ---------------------------------------------------------------- 收集
def collect_files(src_paths) -> list[Path]:
    """递归收集视频文件，按 src 顺序 → 目录字典序 → 原编号升序 排序。"""
    out = []
    for si, sp in enumerate(src_paths):
        sp = Path(sp)
        if sp.is_file():
            if is_video(sp):
                out.append((si, sp))
            continue
        if not sp.is_dir():
            print(f"[警告] 路径不存在，跳过: {sp}")
            continue
        files = [f for f in sp.rglob("*") if f.is_file() and is_video(f)]
        files.sort(key=lambda f: (str(f.parent.relative_to(sp)).lower(),
                                  parse_idx(f), f.name))
        out += [(si, f) for f in files]
    return out


def parse_idx(f: Path) -> int:
    p = parse_stem(f.stem)
    return p["idx"] if p else 10 ** 6


# ---------------------------------------------------------------- 规划
def build_plan(src_paths, out_dir: Path, name: str, layout: str):
    """返回 (plan, errors)。plan = list of dict(src, dst, parsed, num, group_key)."""
    items = collect_files(src_paths)
    errors = []
    if not items:
        return [], ["没有找到任何视频文件"]

    parsed_items = []
    for si, f in items:
        p = parse_stem(f.stem)
        if not p:
            errors.append(f"无法解析文件名: {f}")
            continue
        parsed_items.append((si, f, p))

    # 变体分组：同源同目录 + 去掉 region 的 base stem 视为同一变体
    # 注意：若 parent 本身是 国内/国外 地区子目录，要上提一层，否则同一变体的
    # 国内/国外 会被拆成两个组、编号不共用。
    groups = defaultdict(list)
    for si, f, p in parsed_items:
        stem = f.stem
        reg = p.get("region") or ""
        base = stem[: -len(reg) - 1] if reg and stem.endswith("-" + reg) else stem
        dirkey = f.parent.parent if (reg and f.parent.name == reg) else f.parent
        gk = (si, str(dirkey), base)
        groups[gk].append((si, f, p))

    if not groups:
        return [], errors

    # 排序：src 顺序 → 目录 → 原 idx → 地区(国内先)
    def gkey(gk):
        lst = groups[gk]
        idx = min(x[2]["idx"] for x in lst)
        return (gk[0], gk[1].lower(), idx)

    ordered = sorted(groups.keys(), key=gkey)

    plan = []
    for num, gk in enumerate(ordered, 1):
        lst = sorted(groups[gk], key=lambda x: (region_sort_key(x[2].get("region") or ""), x[1].name))
        for si, f, p in lst:
            region = p.get("region") or ""
            variant_tag = p["head"] + ("-" + p["tail"] if p["tail"] else "")
            new_stem = build_stem(name, p.get("date") or "", variant_tag,
                                  p.get("effect") or "", num, region)
            new_name = new_stem + f.suffix
            sub = region if (layout == "region" and region) else ""
            dst = (out_dir / sub / new_name) if sub else (out_dir / new_name)
            plan.append({"src": f, "dst": dst, "parsed": p, "num": num,
                         "region": region, "group": gk})

    # 冲突检查
    dsts = [normkey(x["dst"]) for x in plan]
    dup = {k for k, v in Counter(dsts).items() if v > 1}
    if dup:
        errors.append(f"目标重名 {len(dup)} 个: {list(dup)[:3]}")
    for x in plan:
        if x["dst"].exists() and normkey(x["dst"]) != normkey(x["src"]):
            errors.append(f"目标已存在: {x['dst']}")
    return plan, errors


# ---------------------------------------------------------------- 执行
def do_apply(plan, out_dir: Path, src_paths, manifest: Path | None,
             keep_empty: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # 两段式：先全部改成临时名（放原目录），再落到最终路径
    tmps = []
    skipped = 0
    for i, x in enumerate(plan):
        src: Path = x["src"]
        dst: Path = x["dst"]
        if normkey(src) == normkey(dst):
            tmps.append((None, dst))
            skipped += 1
            continue
        tmp = src.with_name(f"{TMP_PREFIX}{i}{src.suffix}")
        src.rename(tmp)
        tmps.append((tmp, dst))
    for tmp, dst in tmps:
        if tmp is None:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(dst)
    print(f"[移动] {len(plan) - skipped} 个文件 -> {out_dir}" + (f"（{skipped} 个已就位跳过）" if skipped else ""))

    # 删空目录（源路径之内，且不包括 out 本身）
    if not keep_empty:
        roots = [Path(s) for s in src_paths if Path(s).is_dir()]
        removed = 0
        for r in roots:
            for d in sorted([p for p in r.rglob("*") if p.is_dir()],
                             key=lambda p: len(p.parts), reverse=True):
                try:
                    if not any(d.iterdir()):
                        d.rmdir()
                        removed += 1
                except OSError:
                    pass
            # src 自身如果是子目录且空了（且不是 out）也删掉
            try:
                if r.resolve() != out_dir.resolve() and r.is_dir() and not any(r.iterdir()):
                    r.rmdir(); removed += 1
            except OSError:
                pass
        if removed:
            print(f"[清理] 空目录 {removed} 个")

    # 清单同步
    if manifest and manifest.exists():
        mp = {normkey(x["src"]): str(x["dst"]) for x in plan}
        mp.update({normkey(x["dst"]): str(x["dst"]) for x in plan})
        mj = json.loads(manifest.read_text(encoding="utf-8"))
        changed = 0
        for _, recs in mj.items():
            for rec in recs:
                if not isinstance(rec, dict) or "output" not in rec:
                    continue
                k = normkey(rec["output"])
                if k in mp and rec["output"] != mp[k]:
                    rec["output"] = mp[k]
                    changed += 1
        if changed:
            bak = manifest.with_name(manifest.name + ".bak")
            if not bak.exists():
                shutil.copyfile(manifest, bak)
            manifest.write_text(json.dumps(mj, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[清单] 更新 {changed} 条 -> {manifest}")
    elif manifest:
        print(f"[警告] 清单不存在: {manifest}")


# ---------------------------------------------------------------- 自动找清单
def find_manifest(out_dir: Path):
    """只查固定候选位置（不全局 rglob，避免碰到无关批次的清单）。
    优先级：out 自身 → 父级固定路径/一层子目录 → 再往上。"""
    p = out_dir.resolve()
    for _ in range(4):
        cands = []
        for c in (p / "fission_manifest.json",
                  p / "裂变" / "裂变导出" / "fission_manifest.json",
                  p / "裂变导出" / "fission_manifest.json",
                  p / "裂变视频导出" / "fission_manifest.json"):
            if c.exists():
                cands.append(c)
        cands += [c for c in p.glob("*/fission_manifest.json")]
        if cands:
            return sorted(set(cands), key=lambda x: len(x.parts))[0]
        if p.parent == p:
            break
        p = p.parent
    return None


# ---------------------------------------------------------------- 子命令
def cmd_apply(args):
    out_dir = Path(args.out).resolve()
    src_paths = args.src or [args.out]
    src_paths = [str(Path(s).resolve()) for s in src_paths]

    if args.layout not in ("flat", "region"):
        raise SystemExit("--layout 只能是 flat 或 region")

    plan, errors = build_plan(src_paths, out_dir, args.name, args.layout)
    if errors:
        for e in errors[:20]:
            print("  !!", e)
        print(f"[中止] {len(errors)} 个问题，未做任何改动")
        sys.exit(1)

    groups = len(set(x["num"] for x in plan))
    print(f"源 {len(src_paths)} 个路径 -> {len(plan)} 个文件 / {groups} 组变体")
    print(f"输出目录: {out_dir}（layout={args.layout}）")
    sample = plan if len(plan) <= 6 else plan[:4] + plan[-2:]
    for x in sample:
        sub = (x["dst"].parent.name + "/") if x["dst"].parent != out_dir else ""
        print(f"  {x['src'].parent.name}/{x['src'].name}\n    -> {sub}{x['dst'].name}")
    if len(plan) > 6:
        print("  ...")

    man = Path(args.manifest).resolve() if args.manifest else find_manifest(out_dir)
    print(f"清单: {man if man else '未找到（不同步清单）'}")

    if not args.apply:
        print("\n[预览] 确认无误后加 --apply 执行")
        return

    do_apply(plan, out_dir, src_paths, man, args.keep_empty)


def cmd_check(args):
    out_dir = Path(args.out).resolve()
    files = sorted([f for f in out_dir.rglob("*") if f.is_file() and is_video(f)])
    if not files:
        print("目录里没有视频文件"); return
    problems, by_reg, dramas = [], defaultdict(list), Counter()
    sub_dirs = set()
    for f in files:
        sub_dirs.add(str(f.parent.relative_to(out_dir)))
        p = parse_stem(f.stem)
        if not p:
            problems.append(f"解析失败: {f.name}"); continue
        by_reg[p.get("region") or ""].append(p["idx"])
        dramas[p["drama"]] += 1
        if args.name and p["drama"] != args.name:
            problems.append(f"剧名段不符({p['drama']}): {f.name}")
    print(f"文件 {len(files)} 个; 剧名段: {dict(dramas)}")
    all_nums = [n for nums in by_reg.values() for n in nums]
    unique_nums = set(all_nums)
    max_n = max(unique_nums) if unique_nums else 0
    miss_all = sorted(set(range(1, max_n + 1)) - unique_nums)
    print(f"编号[全体]: 不同编号 {len(unique_nums)} 个, 1..{max_n}, 缺号 {len(miss_all)}")
    if miss_all:
        problems.append(f"缺号: {miss_all[:5]}")
    # 分地区检查重复（跨地区同号是允许的——同一变体国内/国外共用；无地区文件归 '' 组）
    for reg, nums in sorted(by_reg.items()):
        dup = [k for k, v in Counter(nums).items() if v > 1]
        label = reg or "无地区"
        print(f"  编号[{label}]: {len(nums)} 条, 范围 1..{max(nums)}, 重复 {len(dup)}")
        if dup:
            problems.append(f"编号重复[{label}]: {dup[:5]}")
    print(f"子目录: {sorted(sub_dirs)}")
    print(f"问题: {len(problems)}")
    for p_ in problems[:10]:
        print("  !!", p_)
    if args.manifest:
        mj = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        recs = [r for _, v in mj.items() for r in v]
        bad = sum(1 for r in recs if "output" in r and not Path(r["output"]).exists())
        print(f"清单失效路径: {bad}/{len(recs)}")


def main():
    ap = argparse.ArgumentParser(description="无剧名源统一归口 + 平铺重编号")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("apply", help="改名+汇总+重编号（默认预览）")
    a.add_argument("out", help="输出/汇总目录")
    a.add_argument("--name", required=True, help="统一剧名段，如 印尼素材 / 印尼小剧场")
    a.add_argument("--src", action="append", help="源目录（可多次；默认=out 本身递归）")
    a.add_argument("--layout", default="flat", help="flat(默认) 或 region(国内/国外子目录)")
    a.add_argument("--manifest", default=None, help="fission_manifest.json 路径（默认自动找）")
    a.add_argument("--keep-empty", action="store_true", help="保留空掉的源目录")
    a.add_argument("--apply", action="store_true", help="真正执行")
    a.set_defaults(func=cmd_apply)

    c = sub.add_parser("check", help="复核输出目录")
    c.add_argument("out")
    c.add_argument("--name", default=None)
    c.add_argument("--manifest", default=None)
    c.set_defaults(func=cmd_check)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
