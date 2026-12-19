# -*- coding: utf-8 -*-
"""批量验收：给批次里每个任务找到对应成片，逐个跑 verify.py（尺寸/音轨/漏码/排布/声明）。
输出 PASS/FAIL 汇总，有任何 FAIL 返回码 1。

用法：python verify_batch.py --configs <配置目录> --work-root <批次目录> [--jobs 2] [--step 16] [--no-whisper]
"""
import argparse, datetime, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PY = sys.executable


def out_paths(cfg, stem):
    from common import lang_profile
    prof = lang_profile(cfg["lang"])
    naming = cfg.get("naming", {})
    out_dir = cfg["out_dir"]
    if naming.get("subdir"):
        out_dir = os.path.join(out_dir, stem)
    prefix = naming.get("prefix", "国内素材")
    category = naming.get("category", "小剧场")
    operator = naming.get("operator", "SYY")
    date = naming.get("date") or datetime.datetime.now().strftime("%y%m%d")
    ep = ""
    if naming.get("episode"):
        ep = "-" + str(naming["episode"])
    elif naming.get("episode_suffix", False):
        m = re.search(r"Sub[_-]?(\d+)", stem)
        if not m:
            nums = re.findall(r"\d+", stem)
            m = re.match(r"(\d+)", nums[-1]) if nums else None
        ep = f"-{m.group(1).zfill(2)}" if m else ""
    tpl = naming.get("template")

    def out_name(variant_zh):
        if tpl:
            suffix = "" if variant_zh == prof["dub_zh"] else "-" + variant_zh
            return tpl.replace("{variant}", suffix)
        return f"{prefix}-{variant_zh}-{category}-{date}-{operator}-{prof['label_zh']}{ep}.mp4"

    return (os.path.join(out_dir, out_name(prof["dub_zh"])),
            os.path.join(out_dir, out_name("原配音")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", required=True)
    ap.add_argument("--work-root", required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--step", type=int, default=16, help="verify OCR 抽样间隔（越大越快）")
    ap.add_argument("--no-whisper", action="store_true",
                    help="跳过 whisper 回听（默认开启：每条配音版都回听一遍，确认有目标语台词）")
    ap.add_argument("--only", default="", help="只验指定 stem（逗号分隔）")
    a = ap.parse_args()

    items = []
    for f in sorted(os.listdir(a.configs)):
        if not f.endswith(".json"):
            continue
        base_cfg = json.load(open(os.path.join(a.configs, f), encoding="utf-8"))
        stem = base_cfg.get("stem") or os.path.splitext(f)[0]
        if a.only and stem not in a.only.split(","):
            continue
        wd = base_cfg.get("work_dir") or ""
        items.append((stem, os.path.join(wd, "config.resolved.json")))

    def one(it):
        stem, cfg_path = it
        if not os.path.exists(cfg_path):
            return stem, False, "缺少 config.resolved.json（未准备/未合成）"
        try:
            cfg = json.load(open(cfg_path, encoding="utf-8"))
            dub, org = out_paths(cfg, stem)
        except Exception as e:
            return stem, False, f"读取配置/计算文件名失败: {type(e).__name__}"
        if not os.path.exists(dub) or not os.path.exists(org):
            return stem, False, f"缺成片: {os.path.basename(dub)}"
        cmd = [PY, os.path.join(HERE, "verify.py"), "--config", cfg_path,
               "--dubbed", dub, "--original", org, "--step", str(a.step)]
        if a.no_whisper:
            cmd.append("--no-whisper")
        p = subprocess.run(cmd,
                           capture_output=True, text=True, errors="ignore")
        out = (p.stdout or "") + (p.stderr or "")
        key = [l.strip() for l in out.splitlines() if "失败" in l or "检出" in l or "校验完成" in l]
        return stem, (p.returncode == 0), " | ".join(key[-2:])[:180]

    ok = fail = 0
    fails = []
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        futs = {ex.submit(one, it): it for it in items}
        for i, fu in enumerate(as_completed(futs), 1):
            stem, passed, msg = fu.result()
            if passed:
                ok += 1
                print(f"[{i}/{len(items)}] PASS {stem}", flush=True)
            else:
                fail += 1
                fails.append((stem, msg))
                print(f"[{i}/{len(items)}] FAIL {stem}  {msg}", flush=True)
    print(f"\n验收汇总：共 {len(items)} 个任务，PASS {ok}，FAIL {fail}", flush=True)
    for s, m in fails[:20]:
        print(f"  FAIL {s}: {m}", flush=True)
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
