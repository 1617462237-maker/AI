# -*- coding: utf-8 -*-
"""目标语言配音：逐句 edge-tts 合成 → 排程 → 整轨 → schedule_dubbed.json
mode:
  continuous — 从 0s 起顺序连排（旧逻辑，易与画面原声错位）
  anchor     — 每句开口对齐原字幕起点，顺延排程
  align      — 对齐原声：VAD 检测原片每句真实开口/收声，逐句调语速+微调变速，配音严格落在原声位置
"""
import argparse, asyncio, hashlib, os, subprocess, sys, wave
import numpy as np
import edge_tts

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (load_json, save_json, lang_profile, resolve_voice,
                    read_wav_mono, write_wav_mono, trim_silence, wav_duration,
                    probe_video, extract_wav)

SR = 48000
VAD_SR = 16000
# 句间最小留白（秒）。tts 排布与 check_alignment 共用同一口径——以前 tts 用 0.02、
# check_alignment 用 0.04，导致"借空档"句全被判 FAIL（2026-12-19 修）。
NEXT_GAP = 0.03


def synth_all(jobs, cache_dir):
    """jobs: [(key, text, voice, rate, pitch)] pitch 可选（童声用 +Hz）
    共享缓存：环境变量 SD_PREWARM_DIR 存在时，按 tag=md5(text|voice|rate|pitch) 在
    <SD_PREWARM_DIR>/tts/ 下查已预合成的 mp3（预热阶段生成），命中直接复用；
    新合成的也回写共享目录，供同批其它语种/任务复用。"""
    import shutil
    os.makedirs(cache_dir, exist_ok=True)
    _shared_root = os.environ.get("SD_PREWARM_DIR", "")
    shared_tts = os.path.join(_shared_root, "tts") if _shared_root else ""

    async def run():
        # 并发合成。并发数受 edge-tts 限流约束：多进程批量时若每个进程都开 4，
        # 请求总量翻倍会被微软限流，单条 tts 从 30s 涨到 220s+（实测）。
        # 默认 2，可用 TTS_CONCURRENCY 覆盖。
        conc = max(1, int(os.environ.get("TTS_CONCURRENCY", "2")))
        sem = asyncio.Semaphore(conc)

        async def one(job):
            key, text, voice, rate = job[:4]
            pitch = job[4] if len(job) > 4 else "+0Hz"
            tag = hashlib.md5(f"{text}|{voice}|{rate}|{pitch}".encode("utf-8")).hexdigest()[:10]
            path = os.path.join(cache_dir, f"{key}_{tag}.mp3")
            if not (os.path.exists(path) and os.path.getsize(path) > 1200):
                # ① 共享预热缓存命中 → 直接复用（同一文本+音色+语速+音调，内容一致）
                if shared_tts:
                    sp = os.path.join(shared_tts, f"{tag}.mp3")
                    if os.path.exists(sp) and os.path.getsize(sp) > 1200:
                        try:
                            shutil.copyfile(sp, path)
                        except Exception:
                            pass
            if not (os.path.exists(path) and os.path.getsize(path) > 1200):
                async with sem:
                    last_err = None
                    for attempt in range(4):
                        try:
                            await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=pitch).save(path)
                            last_err = None
                            break
                        except Exception as e:
                            last_err = e
                            print(f"  [TTS 重试 {attempt+1}] {key} {type(e).__name__}", flush=True)
                            await asyncio.sleep(2 + attempt * 2)
                    if last_err is not None:
                        raise RuntimeError(f"TTS 合成失败 {key}: {last_err}")
                # ② 新合成的回写共享缓存（原子写，避免并发半截文件）
                if shared_tts:
                    try:
                        os.makedirs(shared_tts, exist_ok=True)
                        sp = os.path.join(shared_tts, f"{tag}.mp3")
                        if not os.path.exists(sp):
                            tmp = sp + f".{os.getpid()}.tmp"
                            shutil.copyfile(path, tmp)
                            os.replace(tmp, sp)
                    except Exception:
                        pass
            paths[key] = path

        await asyncio.gather(*[one(j) for j in jobs])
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
        max_start = ((total_frames - 1) / fps) - durs[-1] + 0.04
        if raw[-1]["end"] > (total_frames - 1) / fps and max_start >= raw[-2]["end"] + gap:
            raw[-1] = dict(start=max_start, end=max_start + durs[-1])
    else:
        for d in durs:
            raw.append(dict(start=t, end=t + d))
            t += d + gap
    return raw


def voiced_intervals(src, work_dir):
    """对源片音轨做能量 VAD，返回静音合并后的语音区间 [(on, off), ...]（秒）"""
    wav = os.path.join(work_dir, "src_audio16k.wav")
    extract_wav(src, wav, sr=VAD_SR)
    w = wave.open(wav, "rb")
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    w.close()
    hop, win = int(0.02 * VAD_SR), int(0.04 * VAD_SR)
    rms = []
    for i in range(0, max(1, len(x) - win), hop):
        seg = x[i:i + win]
        rms.append(float(np.sqrt((seg ** 2).mean())))
    rms = np.array(rms, dtype=np.float32)
    if len(rms) == 0:
        return []
    floor = float(np.percentile(rms, 15))
    peak = float(np.percentile(rms, 95))
    thr = max(0.012, floor * 1.8, floor + 0.15 * (peak - floor))
    voiced = rms > thr
    # 合并 0.10s 内的小空隙
    close = int(round(0.10 / 0.02))
    ivs = []
    i = 0
    n = len(voiced)
    while i < n:
        if not voiced[i]:
            i += 1
            continue
        j = i
        while j < n and voiced[j]:
            j += 1
        if ivs and i - ivs[-1][1] <= close:
            ivs[-1][1] = j
        else:
            ivs.append([i, j])
        i = j
    out = []
    for a, b in ivs:
        on, off = a * 0.02, b * 0.02 + 0.02
        if off - on >= 0.08:
            out.append((on, off))
    return out


def align_targets(lines, fps, total_frames, ivs):
    """按原字幕窗口 + VAD 区间定位每句原声开口/收声：只采纳紧贴字幕起止的语音边界，避免 BGM 长段误判"""
    duration = total_frames / fps
    res = []
    prev_end = 0.0
    for i, ln in enumerate(lines):
        sub_s = ln["f0"] / fps
        sub_e = min(duration, (ln["f1"] + 1) / fps)
        win = max(0.2, sub_e - sub_s)
        # 开口：语音段起点落在 [sub_s-0.25, sub_s+0.35] 内，且不早于上一句收声
        onset = None
        best = 1e9
        for on, off in ivs:
            if on < sub_s - 0.25 or on > sub_s + 0.35 or off < sub_s:
                continue
            if off - on > win * 1.8 + 0.5:
                continue
            if abs(on - sub_s) < best:
                best = abs(on - sub_s); onset = on
        if onset is None:
            onset = sub_s
        # 收声：语音段终点落在 [sub_e-0.35, sub_e+0.40] 内，且起点不早于 sub_s-0.1
        offset = None
        best = 1e9
        for on, off in ivs:
            if off < sub_e - 0.35 or off > sub_e + 0.40 or on < sub_s - 0.1:
                continue
            if off - on > win * 1.8 + 0.5:
                continue
            if abs(off - sub_e) < best:
                best = abs(off - sub_e); offset = off
        if offset is None:
            offset = sub_e
        onset = max(0.0, onset, prev_end + 0.03)
        offset = max(offset, onset + 0.30)
        res.append([onset, offset, sub_s, sub_e])
        prev_end = offset
    # 本句收声不得超过下一句开口-0.05
    for i in range(len(res)):
        next_on = res[i + 1][0] if i + 1 < len(res) else duration - 0.05
        max_end = next_on - 0.05
        if res[i][1] > max_end:
            res[i][1] = max(res[i][0] + 0.28, max_end)
    return res


def cut_wav(path, seconds):
    """把配音 wav 截到 seconds 秒（结尾 30ms 淡出，避免爆音）"""
    seconds = max(0.05, float(seconds))
    out = path + ".cut.wav"
    st = max(0.0, seconds - 0.03)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path,
                    "-af", f"atrim=0:{seconds:.3f},afade=t=out:st={st:.3f}:d=0.03",
                    "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", out], check=True)
    os.replace(out, path)


def fit_line_wav(mp3, wav, target_dur, base_rate, voice, text, key, cache_dir, pitch="+0Hz"):
    """单句合成并按目标时长适配：先改 edge-tts rate，再用 atempo 精修。返回 (wav_path, dur, rate, atempo)"""
    rate0 = int(base_rate)
    tmp_wav = wav + ".raw.wav"
    trim_silence(mp3, tmp_wav)
    d0 = wav_duration(tmp_wav)
    rate_used, atempo_used = rate0, 1.0
    if target_dur > 0.2 and d0 > target_dur * 1.04:   # 配音偏长才压缩；偏短不拉长（窗口可能含静音/音效，保持自然语速）
        need = (1 + rate0 / 100.0) * (d0 / target_dur)
        # 语速上限 +60%（1.6 倍）。再快泰语听不清——超过就别硬压，
        # 交给下面"相邻句合并"把窗口变大、语速自然回落（2026-12-18 实测：
        # 上限 80 时 257 句撞顶，成片语速像机关枪）
        r1 = int(np.clip(round((need - 1) * 100), -30, 55))
        if abs(r1 - rate0) >= 4:
            # 需要新语速：重新合成（走缓存）
            jobs = [(key + "_r", text, voice, r1, pitch)]
            tmp_cache = os.path.join(cache_dir, "fit")
            p1 = synth_all(jobs, tmp_cache)[key + "_r"]
            tmp2 = wav + ".r1.wav"
            trim_silence(p1, tmp2)
            d1 = wav_duration(tmp2)
            if abs(d1 - target_dur) < abs(d0 - target_dur):
                os.replace(tmp2, tmp_wav)
                rate_used = r1
                d0 = d1
    # atempo 精修（用临时文件 + os.replace 覆盖，不删文件）
    final_tmp = wav + ".fit.wav"
    if target_dur > 0.2:
        tempo = float(np.clip(d0 / target_dur, 1.0, 1.15))
        if abs(tempo - 1.0) > 0.025:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp_wav, "-af", f"atempo={tempo:.4f}",
                            "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", final_tmp], check=True)
            os.replace(final_tmp, wav)
            atempo_used = round(tempo, 4)
        else:
            os.replace(tmp_wav, wav)
    else:
        os.replace(tmp_wav, wav)
    return wav, wav_duration(wav), rate_used, atempo_used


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
    max_line_tempo = float(tts_cfg.get("max_line_tempo", 1.30))

    lines = cfg["lines"]
    if not lines:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{duration:.3f}",
                        "-c:a", "pcm_s16le", a.wav], check=True)
        save_json(a.schedule, dict(tempo=1.0, rate=rate, mode=mode, sched=[]))
        print("无对白：生成静音配音轨", a.wav)
        return

    cache = os.path.join(a.work_dir, "tts_cache")
    voices = []
    pitches = []
    child_pitch = str(prof.get("child_pitch", "+55Hz"))
    for ln in lines:
        role = ln.get("voice") or ln.get("voice_hint")
        if role == "child":
            voices.append(resolve_voice("child", prof) if "child" in prof["voices"] else resolve_voice("female", prof))
            pitches.append(child_pitch)
        else:
            voices.append(resolve_voice(role, prof, ln.get("voice_hint")))
            pitches.append("+0Hz")

    # ============ 对齐原声模式 ============
    if mode == "align":
        ivs = voiced_intervals(cfg["src"], a.work_dir)
        work = []
        for i, ln in enumerate(lines):
            item = dict(ln)
            item["_voice"] = voices[i]
            item["_pitch"] = pitches[i]
            item["key"] = ln.get("key", f"S{i+1:02d}")
            work.append(item)
        print(f"[align] 原声语音段 {len(ivs)} 个，字幕句 {len(work)} 句")
        # -------- 排布：合并有上限 + 严禁任何时间重叠（2026-12-19 修） --------
        # 旧实现两处坑：① 合并循环最多 8 轮、每轮只并 1 对，句子密集时轮次用完就停，
        # 剩下句子仍超窗；② 混音直接 += 不检查重叠 → "声音都叠加"。
        MAX_MERGE = int(tts_cfg.get("max_merge", 2))   # 单条最多合并句数（印尼语可调大，2026-12-21）
        fitted = []
        round_i = 0
        while round_i < 40:
            round_i += 1
            targets = align_targets(work, fps, total_frames, ivs)
            jobs0 = [(f"F{round_i}_{i}", w["text"], w["_voice"], rate, w.get("_pitch", "+0Hz")) for i, w in enumerate(work)]
            paths0 = synth_all(jobs0, cache)
            fitted = []
            for i, ln in enumerate(work):
                t_s, t_e, sub_s, sub_e = targets[i]
                target_dur = max(0.25, t_e - t_s)
                wav = os.path.join(cache, f"F{round_i}_{i}.wav")
                wav, dur, rate_used, atempo_used = fit_line_wav(
                    paths0[f"F{round_i}_{i}"], wav, target_dur, rate, ln["_voice"], ln["text"], f"F{round_i}_{i}", cache,
                    ln.get("_pitch", "+0Hz"))
                next_on = targets[i + 1][0] if i + 1 < len(work) else duration - NEXT_GAP
                allowed = max(0.25, next_on - NEXT_GAP - t_s)
                if dur > allowed + 0.01:
                    # 总加速上限 1.12：fit_line_wav 里已经乘过一次 atempo，这里再乘会叠加
                    extra = min(1.12 / max(1.0, atempo_used), max_line_tempo, dur / allowed)
                    if extra > 1.01:
                        tmp = wav + ".tmp.wav"
                        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af", f"atempo={extra:.4f}",
                                        "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", tmp], check=True)
                        os.replace(tmp, wav)
                        atempo_used = round(atempo_used * extra, 4)
                        dur = wav_duration(wav)
                fitted.append(dict(wav=wav, start=t_s, dur=dur, rate=rate_used, atempo=atempo_used,
                                   orig_start=t_s, orig_end=t_e, sub_s=sub_s, sub_e=sub_e))
            bad_i = -1
            for i in range(len(work) - 1):
                # 用下一句"对齐后的实际开口"判断，不能用字幕 f0 —— 对齐会把开口
                # 提前到字幕前 0.25s，用字幕起点会漏判（Sub_01 印尼语实测）
                if fitted[i]["start"] + fitted[i]["dur"] > fitted[i + 1]["start"] + NEXT_GAP:
                    bad_i = i
                    break
            last_over = bool(fitted) and (fitted[-1]["start"] + fitted[-1]["dur"] > duration - NEXT_GAP)
            if bad_i < 0 and last_over and len(work) >= 2:
                # 2026-12-19：末句超片尾也尝试与上一句合并（以前末句直接进截断）
                bad_i = len(work) - 2
            if bad_i < 0 and not last_over:
                break
            if bad_i >= 0:
                a1, a2 = work[bad_i], work[bad_i + 1]
                if a1.get("_merge_n", 1) + a2.get("_merge_n", 1) <= MAX_MERGE:
                    print(f"  [合并] 句窗口过短，合并 {a1['key']}+{a2['key']}：{a1['text'][:16]} + {a2['text'][:16]}")
                    merged = dict(a1)
                    merged["text"] = a1["text"].rstrip() + " " + a2["text"].lstrip()
                    merged["f1"] = a2["f1"]
                    merged["_merge_n"] = a1.get("_merge_n", 1) + a2.get("_merge_n", 1)
                    work[bad_i:bad_i + 2] = [merged]
                    continue
            # 合并到上限仍放不下 / 末句超片尾 → 截断兜底（带淡出），绝不让它压到下一句
            for i, f in enumerate(fitted):
                nxt = fitted[i + 1]["start"] if i + 1 < len(fitted) else duration
                limit = nxt - NEXT_GAP
                if f["start"] + f["dur"] <= limit + 0.001:
                    continue
                allowed = max(0.20, limit - f["start"])
                if f["dur"] > allowed * 1.02:
                    # 总 atempo 封顶 1.30（V1 硬规则）：fit 阶段可能已用 1.15，这里不能再盲乘 1.20
                    # （实测叠到 1.38、总倍率 2.14×）。宁可截断也不把语速拉到听不清。
                    extra = min(1.20, max(1.0, 1.30 / max(1e-6, f["atempo"])), f["dur"] / allowed)
                    if extra > 1.02:
                        tmp = f["wav"] + ".sp.wav"
                        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f["wav"], "-af", f"atempo={extra:.4f}",
                                        "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", tmp], check=True)
                        os.replace(tmp, f["wav"])
                        f["atempo"] = round(f["atempo"] * extra, 4)
                        f["dur"] = wav_duration(f["wav"])
                if f["dur"] > allowed + 0.001:
                    _orig = f["dur"]
                    cut_wav(f["wav"], allowed)
                    f["dur"] = wav_duration(f["wav"])
                    f["truncated"] = True
                    f["trunc_ratio"] = round(1.0 - f["dur"] / max(1e-6, _orig), 3)
                    print(f"  [截断] {work[i]['key']} {_orig:.2f}s -> {f['dur']:.2f}s（窗口不够且已到合并上限）")
            break

        # 收尾：给下一句留出 NEXT_GAP 间隙（只削 ≤80ms 的尾部，听不出）
        # 2026-12-21：循环判据是"越过下一句开口 +0.03"，而 verify 要求"下一句开口前 0.03"，
        # 中间这 60ms 灰区里的句子会被 verify 判 FAIL。这里统一削平。
        for _i in range(len(fitted) - 1):
            _nxt = fitted[_i + 1]["start"]
            _limit = _nxt - NEXT_GAP - 0.001
            _end = fitted[_i]["start"] + fitted[_i]["dur"]
            _over = _end - _limit
            if 0 < _over <= 0.08:
                try:
                    cut_wav(fitted[_i]["wav"], _limit - fitted[_i]["start"])
                    fitted[_i]["dur"] = wav_duration(fitted[_i]["wav"])
                    fitted[_i]["tail_trim"] = round(_over, 3)
                except Exception as _e:
                    print(f"  [警告] 尾裁失败 {work[_i]['key']}: {type(_e).__name__}", flush=True)

        # 硬校验：排布不得有任何重叠（发现即报错，不出坏音频）
        for i in range(len(fitted) - 1):
            if fitted[i]["start"] + fitted[i]["dur"] > fitted[i + 1]["start"] + 0.06:
                raise RuntimeError(
                    f"配音排布重叠: {work[i]['key']} 结束 {fitted[i]['start'] + fitted[i]['dur']:.3f}s > "
                    f"{work[i + 1]['key']} 开口 {fitted[i + 1]['start']:.3f}s")

        n = int(round((duration + 0.05) * SR))
        mix = np.zeros(n, dtype=np.float32)
        for f in fitted:
            x = read_wav_mono(f["wav"])
            st = int(round(f["start"] * SR)); en = min(n, st + len(x))
            if en <= st:
                print(f"  [警告] 起始时间 {f['start']:.2f}s 超出片长，跳过")
                continue
            seg = x[:en - st].copy()
            k = int(0.006 * SR)
            if len(seg) > 2 * k:
                seg[:k] *= np.linspace(0, 1, k, dtype=np.float32)
                seg[-k:] *= np.linspace(1, 0, k, dtype=np.float32)
            mix[st:en] += seg
        raw_wav = os.path.join(a.work_dir, "voice_raw.wav")
        write_wav_mono(raw_wav, mix)

        # 保留原片背景音：no_vocals 垫底，人声段 BGM 闪避（压到 duck 倍），再叠加目标语言配音
        bgm_path = os.path.join(a.work_dir, "no_vocals.wav")
        keep_bgm = bool(tts_cfg.get("keep_bgm", True)) and os.path.exists(bgm_path)
        if keep_bgm:
            duck = float(tts_cfg.get("bgm_duck", 0.28))
            bgm_wav = os.path.join(a.work_dir, "_bgm16k.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", bgm_path,
                            "-t", f"{duration:.3f}", "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", bgm_wav],
                           check=True)
            bgm = read_wav_mono(bgm_wav)
            m = len(bgm)
            gain = np.ones(m, dtype=np.float32)
            # 人声段及前后各 0.15s 渐入渐出压低背景，避免盖过配音
            ramp = int(0.15 * SR)
            for f in fitted:
                s0 = max(0, int(round((f["start"] - 0.15) * SR)))
                s1 = min(m, int(round(f["start"] * SR)))
                e0 = max(0, int(round((f["start"] + f["dur"]) * SR)))
                e1 = min(m, int(round((f["start"] + f["dur"] + 0.20) * SR)))
                if s1 > s0:
                    gain[s0:s1] = np.minimum(gain[s0:s1], np.linspace(1.0, duck, s1 - s0, dtype=np.float32))
                mid = np.clip(gain[e0:e1], duck, 1.0)
                if e1 > e0:
                    gain[e0:e1] = duck + (1.0 - duck) * np.linspace(0, 1, e1 - e0, dtype=np.float32) * (mid / max(mid.max(), 1e-6))
            bgm = bgm * gain
            n2 = max(n, len(bgm))
            final = np.zeros(n2, dtype=np.float32)
            final[:len(bgm)] += bgm
            final[:len(mix)] += mix * float(tts_cfg.get("voice_gain", 1.15))
            bgm_mix = os.path.join(a.work_dir, "voice_with_bgm.wav")
            write_wav_mono(bgm_mix, final)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", bgm_mix,
                            "-af", f"atrim=0:{duration:.3f},loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
                            "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", a.wav], check=True)
            print(f"[BGM] 原片背景音已保留，人声段闪避到 {duck:.2f}")
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw_wav,
                            "-af", f"atrim=0:{duration:.3f},loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
                            "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", a.wav], check=True)

        sched = []
        max_start_err = max_end_err = 0.0
        for i, (ln, f) in enumerate(zip(work, fitted)):
            item = {k: v for k, v in ln.items() if not k.startswith('_')}
            end = f["start"] + f["dur"]
            item.update(start=round(f["start"], 3), end=round(end, 3),
                        orig_start=round(f["orig_start"], 3), orig_end=round(f["orig_end"], 3),
                        rate_used=f["rate"], atempo_used=f["atempo"],
                        truncated=bool(f.get("truncated", False)), trunc_ratio=f.get("trunc_ratio", 0.0),
                        f_start=int(round(f["start"] * fps)), f_end=int(round(end * fps)))
            sched.append(item)
            max_start_err = max(max_start_err, abs(f["start"] - f["orig_start"]))
            max_end_err = max(max_end_err, abs(end - f["orig_end"]))
        for i, s in enumerate(sched):
            s["sub_f0"] = max(0, s["f_start"] - 1)  # 字幕严格按本句配音开口，第一句也不从0开始
        for i, s in enumerate(sched):
            tail = s["f_end"] + 8
            s["sub_f1"] = min(tail, sched[i+1]["sub_f0"] - 1, total_frames - 1) if i + 1 < len(sched) else min(tail, total_frames - 1)
        for i, s in enumerate(sched):
            print(f'  {i+1:02d} 原{s["orig_start"]:5.2f}-{s["orig_end"]:5.2f} 配{s["start"]:5.2f}-{s["end"]:5.2f} '
                  f'起偏{s["start"]-s["orig_start"]:+.2f} 尾偏{s["end"]-s["orig_end"]:+.2f} '
                  f'rate={s["rate_used"]:+d}% atempo={s["atempo_used"]:.2f}  {s["text"][:26]}')
        print(f"[align] 最大开口偏差={max_start_err:.3f}s 最大收声偏差={max_end_err:.3f}s")
        save_json(a.schedule, dict(tempo=1.0, rate=rate, mode=mode, sched=sched))
        print("配音轨:", a.wav)
        return

    # ============ 旧模式：continuous / anchor ============
    jobs = []
    for i, ln in enumerate(lines):
        jobs.append((f"L{i+1:02d}", ln["text"], voices[i], rate, pitches[i]))
    paths = synth_all(jobs, cache)

    durs, wavs = [], []
    for i, (key, text, voice, _rate, _pitch) in enumerate(jobs):
        wav = os.path.join(cache, f"{key}.wav")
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
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw_wav, "-af", ",".join(af),
                    "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", a.wav], check=True)

    sched = []
    for ln, s in zip(lines, raw):
        item = dict(ln)
        item.update(start=round(s["start"], 3), end=round(s["end"], 3),
                    f_start=int(round(s["start"]*fps)), f_end=int(round(s["end"]*fps)))
        sched.append(item)
    for i, s in enumerate(sched):
        s["sub_f0"] = max(0, s["f_start"] - 1)  # 字幕严格按本句配音开口，第一句也不从0开始
    for i, s in enumerate(sched):
        tail = s["f_end"] + 8
        s["sub_f1"] = min(tail, sched[i+1]["sub_f0"] - 1, total_frames - 1) if i + 1 < len(sched) else min(tail, total_frames - 1)
        print(f'  {i+1:02d} {s["start"]:5.2f}-{s["end"]:5.2f}s sub={s["sub_f0"]}-{s["sub_f1"]} {s["text"]}')
    save_json(a.schedule, dict(tempo=tempo, rate=rate, mode=mode, sched=sched))
    print("配音轨:", a.wav)


if __name__ == "__main__":
    main()
