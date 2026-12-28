#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drama_unifier.py — 裂变导出目录的剧名归并 / 统一命名 / 顺序重编号 / 清单同步

子命令:
  scan  <根目录> [--json plan.json]          扫描目录，识别同一部剧的多种写法，产出计划
  apply <根目录> --plan plan.json [--apply]  执行合并与改名（默认只预览，--apply 才动盘）
  check <根目录>                             校验前缀一致性、编号冲突、清单失效路径

文件名约定: 剧名-<6位日期>-<标识>-<手法>-<序号>.mp4
  - 剧名段可能含中英文、空格、逗号、撇号，也可能自带连字符
  - 手法段一律原样保留，本脚本只动剧名段和序号

安全原则:
  - 默认全程预览，只有 --apply 才改磁盘
  - 改名前先扫冲突，撞名直接中止，不覆盖任何文件
  - 只做改名/移动，不重新编码、不改变文件内容
  - fission_manifest.json 存在时同步更新 output 路径，写回前留 .bak

来源: drama-name-unifier skill 的 drama_unifier.py, 2026-12-14 并入 video-fission-derivative,
供 pipeline.py --unify 自动调用(scan -> apply -> check)。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict

_FISSION_SCRIPTS = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills",
                                "video-fission-derivative", "scripts")
if _FISSION_SCRIPTS not in sys.path:
    sys.path.insert(0, _FISSION_SCRIPTS)
from naming import parse_stem

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".webm", ".m4v", ".ts"}
NAME_RE = re.compile(
    r"^(?P<drama>.+?)-(?P<date>\d{6})-(?P<mid>.+?)-(?P<idx>\d+)(?P<ext>\.[A-Za-z0-9]{2,4})$"
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
MANIFEST = "fission_manifest.json"
TMP_PREFIX = ".unifytmp_"


# ---------------------------------------------------------------- 基础工具
def split_title(name: str):
    """拆出中文段和英文段。中文段=全部汉字连写，英文段=去掉汉字后的残留。"""
    cn = "".join(CJK_RE.findall(name))
    en = CJK_RE.sub(" ", name)
    en = re.sub(r"[^0-9A-Za-z' ]+", " ", en)
    en = re.sub(r"\s+", " ", en).strip()
    return cn, en


def norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def is_video(fn: str) -> bool:
    return os.path.splitext(fn)[1].lower() in VIDEO_EXTS


def parse_file(fn: str):
    """解析文件名: v2.11 新格式走 naming.parse_stem, 旧格式由它一并兼容。"""
    ext = os.path.splitext(fn)[1]
    if ext.lower() not in VIDEO_EXTS:
        return None
    stem = fn[:-len(ext)]
    parsed = parse_stem(stem)
    if not parsed:
        return None
    parsed["ext"] = ext
    return parsed


def build_new_name(p, target: str, num: int, width: int) -> str:
    """按文件原格式重组新名: 新格式 类型-手法-剧名-日期-缩写-序号; 旧格式照旧。"""
    idx = str(num).zfill(width)
    if p.get("style") == "fprefix":
        parts = [target, f"{p['date']}裂变-{p.get('syy') or 'syy'}", idx]
        if p.get("region"):
            parts.append(p["region"])
        return "-".join(parts) + p["ext"]
    if p.get("style") == "new":
        parts = ([p["prefix"]] if p.get("prefix") else []) + [p["head"]]
        if p.get("effect"):
            parts.append(p["effect"])
        parts.append(target)
        if p.get("date"):
            parts.append(p["date"])
        if p.get("tail"):
            parts.append(p["tail"])
        parts.append(idx)
        if p.get("region"):
            parts.append(p["region"])
        return "-".join(parts) + p["ext"]
    return f"{target}-{p['date']}-{p['mid']}-{idx}{p['ext']}"


def list_dirs(root: str):
    return sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))


REGION_DIRS = ("国内", "国外")


def folder_inventory(root: str):
    """返回 {文件夹: {"files": [...], "prefixes": Counter, "unparsed": [...]}}

    files 里可能带 "国内/文件名.mp4" 这样的相对路径（v2.13 起剧名文件夹下再分国内/国外）。
    """
    inv = {}
    for d in list_dirs(root):
        path = os.path.join(root, d)
        files = []
        for f in os.listdir(path):
            fp = os.path.join(path, f)
            if os.path.isfile(fp) and is_video(f):
                files.append(f)
            elif os.path.isdir(fp) and f in REGION_DIRS:
                for g in sorted(os.listdir(fp)):
                    if os.path.isfile(os.path.join(fp, g)) and is_video(g):
                        files.append(f"{f}/{g}")
        files.sort()
        pref, unparsed = Counter(), []
        for f in files:
            p = parse_file(os.path.basename(f))
            if p is None:
                unparsed.append(f)
            else:
                pref[p["drama"]] += 1
        inv[d] = {"files": files, "prefixes": pref, "unparsed": unparsed}
    return inv


# ---------------------------------------------------------------- scan
def same_drama(a: str, b: str) -> bool:
    """保守判定：只认中文段相等或包含，避免把共用词的不同剧误合并。"""
    ca, cb = split_title(a)[0], split_title(b)[0]
    if len(ca) >= 4 and ca == cb:
        return True
    if ca and cb:
        short, long_ = sorted([ca, cb], key=len)
        if len(short) >= 6 and short in long_:
            return True
    return False


def pick_canonical(names):
    """优先选同时含中英文的、且最短的名字。"""
    def score(n):
        cn, en = split_title(n)
        return (0 if (cn and en) else 1, len(n))
    return sorted(names, key=score)[0]


def cmd_scan(args):
    root = os.path.abspath(args.root)
    inv = folder_inventory(root)
    if not inv:
        print("目录里没有子文件夹:", root)
        return 1

    total = sum(len(v["files"]) for v in inv.values())
    print(f"根目录: {root}")
    print(f"剧文件夹 {len(inv)} 个，视频 {total} 条\n")

    print("【清单】")
    for d, v in inv.items():
        extra = ""
        if v["prefixes"]:
            if len(v["prefixes"]) > 1:
                extra = f"  前缀混用 {len(v['prefixes'])} 种"
            elif next(iter(v["prefixes"])) != d:
                extra = "  前缀≠文件夹名"
        if v["unparsed"]:
            extra += f"  未识别 {len(v['unparsed'])} 条"
        print(f"  {len(v['files']):>3}  {d}{extra}")

    # 并查集：同剧文件夹聚成组
    parent = {d: d for d in inv}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    dirs = list(inv)
    for i, a in enumerate(dirs):
        for b in dirs[i + 1:]:
            if same_drama(a, b):
                union(a, b)

    buckets = defaultdict(list)
    for d in dirs:
        buckets[find(d)].append(d)

    groups = []
    for members in buckets.values():
        members = sorted(members)
        name = pick_canonical(members) if len(members) > 1 else members[0]
        mismatch = any(
            (len(inv[m]["prefixes"]) > 1) or (inv[m]["prefixes"] and next(iter(inv[m]["prefixes"])) != m)
            for m in members
        )
        renumber = len(members) > 1 or mismatch
        groups.append({"name": name, "folders": members, "renumber": renumber})

    merges = [g for g in groups if len(g["folders"]) > 1]
    print("\n【同剧异名，建议合并】" if merges else "\n【同剧异名】未发现")
    for g in merges:
        n = sum(len(inv[f]["files"]) for f in g["folders"])
        print(f"  -> {g['name']}  ({n} 条)")
        for f in g["folders"]:
            print(f"       = {f}  [{len(inv[f]['files'])} 条]")

    renames = [g for g in groups if len(g["folders"]) == 1 and g["renumber"]]
    if renames:
        print("\n【前缀不统一，建议改名重编】")
        for g in renames:
            print(f"  {g['folders'][0]}  ->  {g['name']}  ({len(inv[g['folders'][0]]['files'])} 条)")

    # 单语文件夹：无法自动判定同剧，分组列出让用户拍板
    cn_only, en_only = [], []
    for d in dirs:
        cn, en = split_title(d)
        if cn and not en:
            cn_only.append(d)
        elif en and not cn:
            en_only.append(d)
    if cn_only or en_only:
        print("\n【单语文件夹】字面无法判断是否同剧，需要人工拍板")
        if cn_only:
            print(f"  只有中文名 {len(cn_only)} 个（常见：外文剧的中文别名，可能对应下面的英文名）")
            for d in cn_only:
                print(f"    {len(inv[d]['files']):>3}  {d}")
        if en_only:
            print(f"  只有英文名 {len(en_only)} 个（通常就是原剧名，无需配对）")
            for d in en_only:
                print(f"    {len(inv[d]['files']):>3}  {d}")
        print("  确认是同一部剧，就把它们写进 plan.json 的同一个 group，name 用中英双语短名")

    plan = {"root": root, "groups": groups}
    # 计划文件默认放在导出目录旁边，不往交付目录里塞文件
    out = args.json or os.path.join(
        os.path.dirname(root), f"drama_plan_{os.path.basename(root)}.json"
    )
    with open(out, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    print(f"\n计划已写入: {out}")
    print("检查无误后: python unify_drama.py apply <根目录> --plan <计划文件> --apply")
    return 0


# ---------------------------------------------------------------- apply
def sync_manifest(mpath, mapping, apply_flag):
    """mapping: 旧绝对路径 -> 新绝对路径。按 basename 匹配清单里的 output。"""
    if not os.path.exists(mpath):
        return 0
    with open(mpath, encoding="utf-8") as f:
        data = json.load(f)
    base_new = {os.path.basename(o): n for o, n in mapping.items()}
    changed = 0
    for records in data.values():
        if not isinstance(records, list):
            continue
        for rec in records:
            if not isinstance(rec, dict) or not rec.get("output"):
                continue
            bn = os.path.basename(str(rec["output"]).replace("\\", "/"))
            if bn in base_new and rec["output"] != base_new[bn]:
                rec["output"] = base_new[bn]
                changed += 1
    if apply_flag and changed:
        shutil.copy2(mpath, mpath + ".bak")
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    return changed


def cmd_apply(args):
    root = os.path.abspath(args.root)
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)

    inv = folder_inventory(root)
    moves = []          # (src_abs, dst_dir, new_name)
    remove_dirs = []
    errors = []

    for g in plan["groups"]:
        target = g["name"]
        folders = [f for f in g["folders"] if f in inv]
        missing = [f for f in g["folders"] if f not in inv]
        if missing and not folders:
            if not os.path.isdir(os.path.join(root, target)):
                print(f"[跳过] 文件夹不存在: {missing}")
            continue
        if missing and folders:
            print(f"[提示] 以下文件夹已不存在，视为已处理: {missing}")
        if not folders:
            continue

        entries = []
        for order, folder in enumerate(folders):
            for fn in sorted(inv[folder]["files"]):
                p = parse_file(os.path.basename(fn))
                if p is None:
                    errors.append(f"{folder}/{fn} 文件名不符合命名模板，原样保留")
                    continue
                # 已是统一剧名的文件夹优先排前，其余按计划顺序、原编号
                rank = (0 if folder == target else 1, order, p["idx"], fn)
                entries.append((rank, p["idx"], fn, folder, p))

        merging = len(folders) > 1
        if not merging and not g.get("renumber") and all(e[4]["drama"] == target for e in entries):
            continue

        entries.sort(key=lambda x: x[0])

        def _variant_key(fn, p):
            """去掉地区段后的名字: 同一变体的 国内/国外 两份共用一个编号（只看文件名, 不看子目录）。"""
            base = os.path.basename(fn)
            stem = base[: -len(p["ext"])] if p.get("ext") else base
            reg = p.get("region") or ""
            if reg and stem.endswith("-" + reg):
                stem = stem[: -(len(reg) + 1)]
            return stem

        num_map, num = {}, 0
        for _rank, _idx, fn, _folder, p in entries:
            k = _variant_key(fn, p)
            if k not in num_map:
                num += 1
                num_map[k] = num
        width = max(2, len(str(num)))
        for rank, idx, fn, folder, p in entries:
            i = num_map[_variant_key(fn, p)]
            new_name = build_new_name(p, target, i, width)
            reg = p.get("region") or ""
            rel_new = f"{reg}/{new_name}" if reg else new_name
            if folder == target and fn == rel_new:
                continue                      # 已经合规，不重复改
            dstdir = os.path.join(root, target, reg) if reg else os.path.join(root, target)
            src = os.path.join(root, folder, *fn.replace("\\", "/").split("/"))
            moves.append((src, dstdir, new_name))

        remove_dirs.extend(f for f in folders if f != target)

    # 冲突预检：目标已存在同名文件（且不是本批要改名的源）
    srcs = {m[0] for m in moves}
    clash = []
    for src, dstdir, new_name in moves:
        dst = os.path.join(dstdir, new_name)
        if os.path.exists(dst) and dst not in srcs:
            clash.append(dst)
    if clash:
        print("[中止] 目标文件已存在，未做任何改动:")
        for c in clash[:20]:
            print("  ", c)
        return 1

    print(f"计划: {len(moves)} 条改名/移动，涉及 {len(remove_dirs)} 个待清空文件夹")
    for src, dstdir, new_name in moves[:5]:
        print(f"  {os.path.basename(src)}\n    -> {os.path.basename(dstdir)}/{new_name}")
    if len(moves) > 5:
        print(f"  ... 其余 {len(moves) - 5} 条同理")

    if not args.apply:
        print("\n[预览] 未改动磁盘，加 --apply 执行")
        return 0

    # 两段式：先全部改成临时名，再落最终名，避免互相覆盖
    staged = []
    for i, (src, dstdir, new_name) in enumerate(moves):
        tmp = os.path.join(os.path.dirname(src), f"{TMP_PREFIX}{i}{os.path.splitext(src)[1]}")
        os.rename(src, tmp)
        staged.append((src, tmp, dstdir, new_name))
    mapping = {}
    for src, tmp, dstdir, new_name in staged:
        dst = os.path.join(dstdir, new_name)
        os.makedirs(dstdir, exist_ok=True)
        os.replace(tmp, dst)
        mapping[src] = dst

    for d in set(remove_dirs):
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            continue
        for sub in REGION_DIRS:
            sp = os.path.join(p, sub)
            if os.path.isdir(sp) and not os.listdir(sp):
                os.rmdir(sp)
        if not os.listdir(p):
            os.rmdir(p)

    # 清单按 basename 同步，需要旧名 -> 新名
    mpath = os.path.join(root, MANIFEST)
    n = sync_manifest(mpath, mapping, True)
    print(f"已完成 {len(moves)} 条改名/移动；清单更新 {n} 条" + ("（备份 .bak）" if n else ""))

    if errors:
        print("\n未处理（需人工）:")
        for e in errors:
            print("  ", e)

    print("\n建议再跑一次 check 复核：python unify_drama.py check <根目录>")
    return 0


# ---------------------------------------------------------------- check
def cmd_check(args):
    root = os.path.abspath(args.root)
    inv = folder_inventory(root)
    total = sum(len(v["files"]) for v in inv.values())
    print(f"{len(inv)} 个文件夹 / {total} 条视频")

    bad_prefix, dup_idx, unparsed = [], [], []
    for d, v in inv.items():
        seen = Counter()
        for fn in v["files"]:
            p = parse_file(os.path.basename(fn))
            if p is None:
                unparsed.append(f"{d}/{fn}")
                continue
            if p["drama"] != d:
                bad_prefix.append(f"{d}/{fn}")
            seen[(p["idx"], p.get("region") or "")] += 1
        for (idx, reg), c in seen.items():
            if c > 1:
                dup_idx.append(f"{d} 序号 {idx}{('-'+reg) if reg else ''} 重复 {c} 次")

    print(f"前缀与文件夹名不一致: {len(bad_prefix)}")
    for x in bad_prefix[:10]:
        print("  ", x)
    print(f"序号重复: {len(dup_idx)}")
    for x in dup_idx[:10]:
        print("  ", x)
    print(f"文件名无法解析: {len(unparsed)}")
    for x in unparsed[:10]:
        print("  ", x)

    mpath = os.path.join(root, MANIFEST)
    dead = []
    if os.path.exists(mpath):
        with open(mpath, encoding="utf-8") as f:
            data = json.load(f)
        outs = [r["output"] for recs in data.values() if isinstance(recs, list)
                for r in recs if isinstance(r, dict) and r.get("output")]
        dead = [o for o in outs if not os.path.exists(o)]
        print(f"清单条目 {len(outs)}，失效路径 {len(dead)}"
              + ("（多为手工删除成片所致，交付不影响）" if dead else ""))
        for x in dead[:5]:
            print("  ", x)
    else:
        print("无 fission_manifest.json，跳过清单校验")

    ok = not bad_prefix and not dup_idx and not unparsed
    print("\n命名结论:", "全部合规" if ok else "存在待修项")
    if dead:
        print(f"另: 清单有 {len(dead)} 条指向已删除文件，需要的话可重跑 fission 或用清单过滤")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="裂变导出目录的剧名归并 / 统一命名")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫描并产出合并/改名计划")
    s.add_argument("root")
    s.add_argument("--json", help="计划输出路径（默认 <根目录>/drama_plan.json）")
    s.set_defaults(func=cmd_scan)

    a = sub.add_parser("apply", help="按计划执行合并与改名")
    a.add_argument("root")
    a.add_argument("--plan", required=True)
    a.add_argument("--apply", action="store_true", help="真正动盘（默认只预览）")
    a.set_defaults(func=cmd_apply)

    c = sub.add_parser("check", help="校验前缀/编号/清单")
    c.add_argument("root")
    c.set_defaults(func=cmd_check)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
