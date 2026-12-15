# -*- coding: utf-8 -*-
"""目标语言配音：逐句 edge-tts 合成 → 排程 → 整轨 → schedule_dubbed.json"""
import argparse, asyncio, hashlib, os, subprocess, sys
import numpy as np
import edge_tts

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (load_json, save_json, lang_profile, resolve_voice,
                    read_wav_mono, write_wav_mono, trim_silence, wav_duration,
                    probe_video)

SR = 48000


def synth_all(jobs, cache_dir):
    os.makedirs(cache_dir, exist_ok=True)
    async def run():
        for key, text, voice, rate in jobs:
            tag = hashlib.md5(f"{text}|{voice}|{rate}".encode("utf-8")).hexdigest()[:10]
            path = os.path.join(cache_dir, f"{key}_{tag}.mp3")
            if not (os.path.exists(path) and os.path.getsize(path) > 1200):
                last_err = None
                for attempt in range(4):
                    try:
                        await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%").save(path)
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        print(f"  [TTS 重试 {attempt+1}] {key} {type(e).__name__}")
                        try:
                            if os.path.exists(path): os.remove(path)
                        except OSError:
                            pass
                        await asyncio.sleep(2 + attempt * 2)
                if last_err is not None:
                    raise RuntimeError(f"TTS 合成失败 {key}: {last_err}")
            paths[key] = path
    paths = {}
    asyncio.run(run())
    return paths


def schedule_lines(lines, durs, fps, total_frames, mode, gap):
    t = 0.06
    raw = []
    if mode == "anchor":
        for ln, d in zip(lines, durs):
            st = max(ln["f0"] / fps, t)
            raw.append(dict(start=st, end=st + d))
            t = st + d + gap
        # 收尾行超片尾：只前移最后一句
        max_start = ((total_frames - 1) / fps) - durs[-1] + 0.04
        if raw[-1]["end"] > (total_frames - 1) / fps and max_start >= raw[-2]["end"] + gap:
            raw[-1] = dict(start=max_start, end=max_start + durs[-1])
    else:
        for d in durs:
            raw.append(dict(start=t, end=t + d))
            t += d + gap
    return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--work-dir", required=True)
    a = ap.parse_args()

    cfg = load_json(a.config)
    os.makedirs(a.work_dir, exist_ok=True)
    prof = lang_profile(cfg["lang"])
    info = probe_video(cfg["src"])
    fps = info["fps"]
    total_frames = cfg.get("total_frames", info["frames"])
    duration = total_frames / fps
    tts_cfg = cfg.get("tts", {})
    rate = int(tts_cfg.get("rate", prof.get("rate", 0)))
    gap = float(tts_cfg.get("gap", 0.07))
    mode = tts_cfg.get("mode", "continuous")
    target_lufs = tts_cfg.get("target_lufs", -15)
    tempo_max = float(tts_cfg.get("tempo_max", 1.7))

    lines = cfg["lines"]
    if not lines:
        # 无对白素材：配音版用静音轨，仍然输出两个版本
        subprocess.run([FFMPEG if False else "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{duration:.3f}",
                        "-c:a", "pcm_s16le", a.wav], check=True)
        save_json(a.schedule, dict(tempo=1.0, rate=rate, mode=mode, sched=[]))
        print("无对白：生成静音配音轨", a.wav)
        return
    jobs = []
    for i, ln in enumerate(lines):
        voice = resolve_voice(ln.get("voice"), prof, ln.get("voice_hint"))
        jobs.append((f"L{i+1:02d}", ln["text"], voice, rate))
    paths = synth_all(jobs, os.path.join(a.work_dir, "tts_cache"))

    durs, wavs = [], []
    for i, (key, text, voice, _) in enumerate(jobs):
        wav = os.path.join(a.work_dir, "tts_cache", f"{key}.wav")
        trim_silence(paths[key], wav)
        durs.append(wav_duration(wav)); wavs.append(wav)

    raw_total = (0.06 if mode != "anchor" else 0) + sum(durs) + gap * (len(durs) - 1)
    raw = schedule_lines(lines, durs, fps, total_frames, mode, gap)
    total_end = raw[-1]["end"]
    tempo = 1.0
    if total_end > duration - 0.08:
        tempo = total_end / (duration - 0.10)
        raw = [dict(start=s["start"]/tempo, end=s["end"]/tempo) for s in raw]
        total_end = raw[-1]["end"]
        if tempo > tempo_max:
            print(f"[警告] 全局变速 {tempo:.3f} 超过建议上限 {tempo_max}，建议缩短译文或降低 rate")
    print(f"rate={rate}% mode={mode} raw_total={raw_total:.2f}s tempo={tempo:.4f} final_end={total_end:.2f}s / {duration:.2f}s")

    n = int(round((total_end + 0.25) * SR))
    mix = np.zeros(n, dtype=np.float32)
    for s, wav in zip(raw, wavs):
        x = read_wav_mono(wav)
        st = int(round(s["start"] * SR)); en = min(n, st + len(x))
        seg = x[:en-st].copy()
        k = int(0.006 * SR)
        if len(seg) > 2*k:
            seg[:k] *= np.linspace(0, 1, k, dtype=np.float32)
            seg[-k:] *= np.linspace(1, 0, k, dtype=np.float32)
        mix[st:en] += seg
    raw_wav = os.path.join(a.work_dir, "voice_raw.wav")
    write_wav_mono(raw_wav, mix)

    af = []
    if tempo > 1.001:
        af.append(f"atempo={tempo:.4f}")
    af += [f"atrim=0:{duration:.3f}", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11"]
    subprocess.run([ "ffmpeg", "-y", "-v", "error", "-i", raw_wav, "-af", ",".join(af),
                     "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", a.wav ], check=True)

    sched = []
    for ln, s in zip(lines, raw):
        item = dict(ln)
        item.update(start=round(s["start"], 3), end=round(s["end"], 3),
                    f_start=int(round(s["start"]*fps)), f_end=int(round(s["end"]*fps)))
        sched.append(item)
    for i, s in enumerate(sched):
        s["sub_f0"] = 0 if i == 0 else max(0, s["f_start"] - 1)
    for i, s in enumerate(sched):
        tail = s["f_end"] + 8
        s["sub_f1"] = min(tail, sched[i+1]["sub_f0"] - 1, total_frames - 1) if i + 1 < len(sched) else min(tail, total_frames - 1)
        print(f'  {i+1:02d} {s["start"]:5.2f}-{s["end"]:5.2f}s sub={s["sub_f0"]}-{s["sub_f1"]} {s["text"]}')
    save_json(a.schedule, dict(tempo=tempo, rate=rate, mode=mode, sched=sched))
    print("配音轨:", a.wav)


if __name__ == "__main__":
    main()
