# -*- coding: utf-8 -*-
"""一键跑双版本：改配音版 + 原声版"""
import argparse, datetime, os, re, shutil, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, save_json, probe_video, lang_profile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def naming_subdir(cfg, stem):
    n = cfg.get("naming", {})
    if n.get("subdir"):
        return stem
    return ""


def build_out_name(cfg, variant_zh, stem=None):
    """导出文件名（2026-12-22 第十五轮新口径）

    market 风格（默认，新批次）：
        配音版   <市场>小剧场-<语种>-<YYMMDD>-<SYY>-<NN>.mp4
                例：英语小剧场-英语-261222-SYY-04.mp4
        原声版   <市场>小剧场-视频原配音-<YYMMDD>-<SYY>-<NN>.mp4
                例：西班牙语小剧场-视频原配音-261222-SYY-04.mp4
    旧口径（config 里显式给了 naming.prefix 或 naming.style="legacy"）：
        国内素材-<XX配音|原配音>-小剧场-<YYMMDD>-SYY-<语言>[-NN].mp4

    优先级：naming.template > naming.style(market/legacy) > 默认 market
    """
    naming = cfg.get("naming", {}) or {}
    prof = lang_profile(cfg["lang"])
    lang_label = prof["label_zh"]
    market = prof.get("market_zh") or lang_label
    category = naming.get("category", "小剧场")
    operator = naming.get("operator", "SYY")
    date = naming.get("date") or datetime.datetime.now().strftime("%y%m%d")
    stem = stem or cfg.get("stem") or os.path.splitext(os.path.basename(cfg["src"]))[0]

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
    if tpl:
        suffix = "" if variant_zh == prof["dub_zh"] else "-" + variant_zh
        return tpl.replace("{variant}", suffix)

    style = naming.get("style") or ("legacy" if naming.get("prefix") else "market")
    if style == "market":
        mid = lang_label if variant_zh == prof["dub_zh"] else "视频原配音"
        return f"{market}{category}-{mid}-{date}-{operator}{ep}.mp4"
    return f"{naming.get('prefix', '国内素材')}-{variant_zh}-{category}-{date}-{operator}-{lang_label}{ep}.mp4"


def call(script, *args):
    cmd = [PY, os.path.join(HERE, script), *[str(x) for x in args]]
    print("+", " ".join(cmd), flush=True)
    t0 = time.time()
    subprocess.run(cmd, check=True)
    print(f"[耗时] {script}: {time.time()-t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--variant", choices=["both", "dubbed", "original"], default="both")
    ap.add_argument("--prepare", action="store_true",
                    help="先跑归一化+快速定位+字幕带取词+翻译生成 config，再合成")
    a = ap.parse_args()

    if a.prepare:
        call("prepare.py", "--base", a.config)
        # prepare.py 把完整配置写到 work_dir/config.json
        base = load_json(a.config)
        stem = base.get("stem") or os.path.splitext(os.path.basename(base["src"]))[0]
        work = base.get("work_dir") or os.path.join(HERE, "_work", stem)
        a.config = os.path.join(work, "config.json")

    cfg = load_json(a.config)
    src = cfg["src"]
    stem = cfg.get("stem") or os.path.splitext(os.path.basename(src))[0]
    lang = cfg["lang"]
    out_dir = cfg["out_dir"]
    # 批量时同名规范会撞名：用命名子目录区分源片（单条可不设）
    if naming_subdir(cfg, stem):
        out_dir = os.path.join(out_dir, naming_subdir(cfg, stem))
    os.makedirs(out_dir, exist_ok=True)
    work = cfg.get("work_dir") or os.path.join(out_dir, "_work", stem)
    os.makedirs(work, exist_ok=True)
    info = probe_video(src)
    total = info["frames"]
    cfg["total_frames"] = total
    cfg_path = os.path.join(work, "config.resolved.json")
    save_json(cfg_path, cfg)

    sched_dubbed = os.path.join(work, "schedule_dubbed.json")
    sched_original = os.path.join(work, "schedule_original.json")
    voice_wav = os.path.join(work, "voice.wav")
    layers = os.path.join(work, "layers")
    os.makedirs(layers, exist_ok=True)

    orig_sched = []
    for i, ln in enumerate(cfg["lines"]):
        item = dict(ln)
        item.update(key=ln.get("key", f"L{i+1:02d}"),
                    sub_f0=int(ln["f0"]), sub_f1=int(ln.get("f1", ln["f0"] + 25)))
        orig_sched.append(item)
    save_json(sched_original, dict(sched=orig_sched))

    # 导出命名：见 build_out_name()（2026-12-22 新口径 <市场>小剧场-<语种|视频原配音>-<YYMMDD>-SYY-NN）
    prof = lang_profile(cfg["lang"])

    def out_name(variant_zh):
        return build_out_name(cfg, variant_zh, stem)

    outputs = {}
    out_dub = os.path.join(out_dir, out_name(prof["dub_zh"]))
    out_orig = os.path.join(out_dir, out_name("原配音"))  # 音轨=源片原语言，绝不生成目标语言配音

    if a.variant == "both" and not cfg["lines"]:
        # 无对白素材：不生成配音，直接用源片音轨出两版（只打码 + CTA + 目标语字幕层为空）
        call("render_layers.py", "--config", cfg_path, "--schedule", sched_original, "--out-dir", layers)
        call("compose.py", "--config", cfg_path, "--schedule", sched_original, "--layers", layers,
             "--variant", "original", "--out", out_dub)
        call("compose.py", "--config", cfg_path, "--schedule", sched_original, "--layers", layers,
             "--variant", "original", "--out", out_orig)
        outputs = dict(dubbed=out_dub, original=out_orig)
    elif a.variant == "both":
        # 保留原片背景音：若开启且尚未分离，则本条先分离。
        # 同一源片的多个语种共用分离结果（demucs 很贵，重复跑纯浪费）：
        # config.separate_cache 指向共享目录，命中就复制过来。
        if cfg.get("tts", {}).get("keep_bgm", True) and not os.path.exists(os.path.join(work, "no_vocals.wav")):
            sc = cfg.get("separate_cache")
            if sc and os.path.exists(os.path.join(sc, "no_vocals.wav")):
                os.makedirs(work, exist_ok=True)
                for name in ("no_vocals.wav", "vocals.wav"):
                    shutil.copy2(os.path.join(sc, name), os.path.join(work, name))
                print(f"[复用] 人声分离结果 {sc}", flush=True)
            else:
                tgt = sc or work
                call("separate.py", "--src", cfg["src"], "--work-dir", tgt)
                if tgt != work:
                    os.makedirs(work, exist_ok=True)
                    for name in ("no_vocals.wav", "vocals.wav"):
                        shutil.copy2(os.path.join(tgt, name), os.path.join(work, name))
        call("tts.py", "--config", cfg_path, "--schedule", sched_dubbed,
             "--wav", voice_wav, "--work-dir", work)
        call("render_layers.py", "--config", cfg_path, "--schedule", sched_dubbed, "--out-dir", layers)
        # 一次解码同时输出两版，批量时省一半时间
        call("compose.py", "--config", cfg_path, "--schedule", sched_dubbed,
             "--schedule-original", sched_original, "--layers", layers, "--variant", "both",
             "--wav", voice_wav, "--dubbed-out", out_dub, "--original-out", out_orig)
        outputs = dict(dubbed=out_dub, original=out_orig)
    else:
        if a.variant == "dubbed":
            call("tts.py", "--config", cfg_path, "--schedule", sched_dubbed,
                 "--wav", voice_wav, "--work-dir", work)
            call("render_layers.py", "--config", cfg_path, "--schedule", sched_dubbed, "--out-dir", layers)
            call("compose.py", "--config", cfg_path, "--schedule", sched_dubbed, "--layers", layers,
                 "--variant", "dubbed", "--wav", voice_wav, "--out", out_dub)
            outputs["dubbed"] = out_dub
        else:
            if not os.path.exists(os.path.join(layers, "meta.json")):
                call("render_layers.py", "--config", cfg_path, "--schedule", sched_original, "--out-dir", layers)
            call("compose.py", "--config", cfg_path, "--schedule", sched_original, "--layers", layers,
                 "--variant", "original", "--out", out_orig)
            outputs["original"] = out_orig

    for k, v in outputs.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
