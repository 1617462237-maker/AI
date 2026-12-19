# -*- coding: utf-8 -*-
"""预热（Prewarm）：把耗时的网络请求从出片主流程里挪出来，批量并发提前做完。

两个阶段：
  1) --stage translate：读每条任务的 workdir/segments.json（OCR+ASR 切句后的中文台词），
     按语种把所有待译文本汇总、去重，用 4~6 并发一次性译完写入共享缓存
     {SD_PREWARM_DIR}/tr_<lang>.json（键=原文，按语种隔离，绝不串语种）。
  2) --stage tts：读每条任务的 workdir/config.json（已翻译+分好音色），
     把 (文本|音色|语速|音调) 去重后并发合成到 {SD_PREWARM_DIR}/tts/<tag>.mp3。

运行 prepare.py / tts.py 时只要环境变量 SD_PREWARM_DIR 指向同一目录，就会自动命中，
没命中的照常走原流程。预热失败只是没加速，不影响成片质量。

用法：
  python prewarm.py --stage translate --configs <配置目录> [--jobs 4]
  python prewarm.py --stage tts       --configs <配置目录> [--jobs 6]
"""
import argparse, asyncio, hashlib, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _target_name(lang, prof):
    return ("西班牙语（墨西哥）" if lang == "es-MX" else
            "印尼语" if lang == "id" else "英语" if lang == "en" else
            "西班牙语" if lang.startswith("es") else
            "泰语" if lang == "th" else prof["label_zh"])


def _load_cfgs(configs_dir):
    out = []
    for f in sorted(os.listdir(configs_dir)):
        if f.endswith(".json"):
            try:
                out.append((f, json.load(open(os.path.join(configs_dir, f), encoding="utf-8"))))
            except Exception as e:
                print(f"[跳过] {f}: {e}")
    return out


def stage_translate(configs, cache_dir, jobs=4):
    from prepare import translate
    from common import lang_profile
    t0 = time.time()
    # 按语种汇总待译文本（去重）
    by_lang = {}   # lang -> {work_dir: [texts]}
    for f, cfg in configs:
        lang = cfg.get("lang", "")
        wd = cfg.get("work_dir") or ""
        sp = os.path.join(wd, "segments.json")
        if not os.path.exists(sp):
            print(f"[跳过] {f}: 无 segments.json（先跑 prepare --ocr-only）")
            continue
        try:
            segs = json.load(open(sp, encoding="utf-8")).get("segments", [])
        except Exception as e:
            print(f"[跳过] {f}: segments 读取失败 {e}")
            continue
        by_lang.setdefault(lang, {}).setdefault(wd, []).extend(
            s["text"] for s in segs if s.get("text"))

    os.makedirs(cache_dir, exist_ok=True)
    total_new = total_hit = 0
    for lang, per_wd in by_lang.items():
        prof = lang_profile(lang)
        target = _target_name(lang, prof)
        cache_path = os.path.join(cache_dir, f"tr_{lang}.json")
        cache = {}
        if os.path.exists(cache_path):
            try:
                cache = json.load(open(cache_path, encoding="utf-8"))
            except Exception:
                cache = {}
        all_texts = set()
        for texts in per_wd.values():
            all_texts.update(t for t in texts if t)
        missing = [t for t in sorted(all_texts) if t not in cache]
        hit = len(all_texts) - len(missing)
        total_hit += hit
        print(f"[翻译预热] {lang}: 共 {len(all_texts)} 句，已缓存 {hit}，待译 {len(missing)}（目标语种={target}）", flush=True)
        if not missing:
            continue
        batches = [missing[i:i + 20] for i in range(0, len(missing), 20)]

        def work(b):
            return b, translate(b, target)

        ok_n = fail_n = 0
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
            futs = [ex.submit(work, b) for b in batches]
            for k, fu in enumerate(as_completed(futs), 1):
                try:
                    b, arr = fu.result()
                    for src, dst in zip(b, arr):
                        if dst and dst.strip():
                            cache[src] = dst.strip()
                            ok_n += 1
                except Exception as e:
                    fail_n += 1
                    print(f"  [警告] 一批翻译失败（运行时重试）: {type(e).__name__} {str(e)[:60]}", flush=True)
                if k % 5 == 0 or k == len(futs):
                    # 增量落盘，避免中断白干
                    tmp = cache_path + f".{os.getpid()}.tmp"
                    json.dump(cache, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
                    os.replace(tmp, cache_path)
                    print(f"  [{k}/{len(futs)}] 累计已译 {ok_n} 句，失败批次 {fail_n}", flush=True)
        total_new += ok_n
        print(f"[翻译预热] {lang} 完成：新增 {ok_n}，失败批次 {fail_n}，耗时 {time.time()-t0:.0f}s", flush=True)
    print(f"[翻译预热] 全部完成：新增 {total_new}，命中已有 {total_hit}，总耗时 {time.time()-t0:.0f}s", flush=True)
    return 0


def stage_tts(configs, cache_dir, jobs=6):
    import edge_tts
    from common import lang_profile, resolve_voice
    t0 = time.time()
    out_dir = os.path.join(cache_dir, "tts")
    os.makedirs(out_dir, exist_ok=True)
    # 收集所有任务的合成任务（按 tag 去重）
    jobs_map = {}      # tag -> (text, voice, rate, pitch)
    for f, cfg in configs:
        wd = cfg.get("work_dir") or ""
        cp = os.path.join(wd, "config.json")
        if not os.path.exists(cp):
            print(f"[跳过] {f}: 无 config.json（先跑完整 prepare）")
            continue
        try:
            gen = json.load(open(cp, encoding="utf-8"))
        except Exception:
            continue
        lang = gen.get("lang", cfg.get("lang", ""))
        prof = lang_profile(lang)
        rate = int(gen.get("tts", {}).get("rate", prof.get("rate", 0)))
        child_pitch = str(prof.get("child_pitch", "+55Hz"))
        for ln in gen.get("lines", []):
            text = (ln.get("text") or "").strip()
            if not text:
                continue
            role = ln.get("voice") or ln.get("voice_hint") or "female"
            if role == "child":
                voice = resolve_voice("child", prof) if "child" in prof["voices"] else resolve_voice("female", prof)
                pitch = child_pitch
            else:
                voice = resolve_voice(role, prof, ln.get("voice_hint"))
                pitch = "+0Hz"
            tag = hashlib.md5(f"{text}|{voice}|{rate}|{pitch}".encode("utf-8")).hexdigest()[:10]
            jobs_map[tag] = (text, voice, rate, pitch)
    todo = {t: j for t, j in jobs_map.items()
            if not (os.path.exists(os.path.join(out_dir, f"{t}.mp3"))
                    and os.path.getsize(os.path.join(out_dir, f"{t}.mp3")) > 1200)}
    print(f"[配音预热] 去重后 {len(jobs_map)} 条，已有 {len(jobs_map)-len(todo)}，待合成 {len(todo)}（并发 {jobs}）", flush=True)
    if not todo:
        return 0

    async def run():
        sem = asyncio.Semaphore(max(1, jobs))
        done = 0
        fail = 0

        async def one(tag, text, voice, rate, pitch):
            nonlocal done, fail
            path = os.path.join(out_dir, f"{tag}.mp3")
            async with sem:
                for attempt in range(4):
                    try:
                        tmp = path + f".{os.getpid()}.tmp.mp3"
                        await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=pitch).save(tmp)
                        os.replace(tmp, path)
                        done += 1
                        break
                    except Exception as e:
                        if attempt == 3:
                            fail += 1
                            print(f"  [警告] 预热合成失败（运行时重试）: {type(e).__name__}", flush=True)
                        else:
                            await asyncio.sleep(2 + attempt * 2)

        await asyncio.gather(*[one(t, *j) for t, j in todo.items()])
        print(f"[配音预热] 完成 {done}，失败 {fail}", flush=True)

    asyncio.run(run())
    print(f"[配音预热] 总耗时 {time.time()-t0:.0f}s", flush=True)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["translate", "tts"], required=True)
    ap.add_argument("--configs", required=True, help="批次配置目录（每条一个 json）")
    ap.add_argument("--jobs", type=int, default=0, help="并发数：translate 默认 4，tts 默认 6")
    ap.add_argument("--cache-dir", default="", help="共享缓存目录（默认取 SD_PREWARM_DIR）")
    a = ap.parse_args()
    cache_dir = a.cache_dir or os.environ.get("SD_PREWARM_DIR") or ""
    if not cache_dir:
        raise SystemExit("需要 --cache-dir 或环境变量 SD_PREWARM_DIR")
    configs = _load_cfgs(a.configs)
    if not configs:
        raise SystemExit(f"配置目录为空: {a.configs}")
    if a.stage == "translate":
        rc = stage_translate(configs, cache_dir, a.jobs or 4)
    else:
        rc = stage_tts(configs, cache_dir, a.jobs or 6)
    sys.exit(rc)


if __name__ == "__main__":
    main()
