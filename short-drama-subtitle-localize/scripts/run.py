# -*- coding: utf-8 -*-
"""一键跑双版本：改配音版 + 原声版"""
import argparse, datetime, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, save_json, probe_video, lang_profile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def call(script, *args):
    cmd = [PY, os.path.join(HERE, script), *[str(x) for x in args]]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--variant", choices=["both", "dubbed", "original"], default="both")
    a = ap.parse_args()

    cfg = load_json(a.config)
    src = cfg["src"]
    stem = cfg.get("stem") or os.path.splitext(os.path.basename(src))[0]
    lang = cfg["lang"]
    out_dir = cfg["out_dir"]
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

    # 导出命名：国内素材-<原配音|XX配音>-小剧场-<YYMMDD>-SYY-<语言>.mp4
    naming = cfg.get("naming", {})
    prefix = naming.get("prefix", "国内素材")
    category = naming.get("category", "小剧场")
    operator = naming.get("operator", "SYY")
    date = naming.get("date") or datetime.datetime.now().strftime("%y%m%d")
    prof = lang_profile(cfg["lang"])
    lang_label = prof["label_zh"]
    def out_name(variant_zh):
        return f"{prefix}-{variant_zh}-{category}-{date}-{operator}-{lang_label}.mp4"

    outputs = {}
    if a.variant in ("both", "dubbed"):
        call("tts.py", "--config", cfg_path, "--schedule", sched_dubbed,
             "--wav", voice_wav, "--work-dir", work)
        call("render_layers.py", "--config", cfg_path, "--schedule", sched_dubbed, "--out-dir", layers)
        out = os.path.join(out_dir, out_name(prof["dub_zh"]))
        call("compose.py", "--config", cfg_path, "--schedule", sched_dubbed, "--layers", layers,
             "--variant", "dubbed", "--wav", voice_wav, "--out", out)
        outputs["dubbed"] = out

    if a.variant in ("both", "original"):
        if not os.path.exists(os.path.join(layers, "meta.json")):
            call("render_layers.py", "--config", cfg_path, "--schedule", sched_original, "--out-dir", layers)
        out = os.path.join(out_dir, out_name("原配音"))  # 音轨=源片原语言，绝不生成目标语言配音
        call("compose.py", "--config", cfg_path, "--schedule", sched_original, "--layers", layers,
             "--variant", "original", "--out", out)
        outputs["original"] = out

    for k, v in outputs.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
