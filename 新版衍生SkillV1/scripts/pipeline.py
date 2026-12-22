# -*- coding: utf-8 -*-
"""分阶段流水线（新版衍生 Skill V1）：体检 → 预分离 → 切句(OCR-only) → 预热翻译 →
正式 prepare → 预热配音 → 出片前质检闸 → 合成 → 全量验收。

特点：
- 每阶段有明确产出；前一步失败/质检不过不会污染后面
- 预热（翻译+配音）把网络请求挪出主流程，成片内容与现流程一致（同一 prompt/音色/参数）
- 支持从任意阶段开始（--from）与断点续跑（已完成的 prepare/合成会跳过）

用法：
  python pipeline.py --configs <配置目录> --work-root <批次目录> --log-dir <日志目录> \\
      [--jobs 2] [--tr-jobs 4] [--tts-jobs 6] [--from ocr] [--to verify] [--skip-verify]
"""
import argparse, json, os, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
STAGES = ["probe", "separate", "ocr", "prewarm_tr", "prepare", "prewarm_tts", "gate", "compose", "verify"]


def call(cmd_list, log_path, env):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8", errors="ignore") as lf:
        p = subprocess.run(cmd_list, stdout=lf, stderr=subprocess.STDOUT, env=env)
    return p.returncode


def load_configs(cfg_dir):
    out = []
    for f in sorted(os.listdir(cfg_dir)):
        if f.endswith(".json"):
            out.append((f, os.path.join(cfg_dir, f), json.load(open(os.path.join(cfg_dir, f), encoding="utf-8"))))
    return out


def run_parallel(items, fn, jobs, label):
    """items: [(name, ...)]; fn(item) 返回 (name, rc)"""
    ok = fail = 0
    fails = []

    def wrap(it):
        try:
            return fn(it)
        except Exception as e:
            return (str(it)[:40], 99, f"{type(e).__name__}: {e}")

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        futs = [ex.submit(wrap, it) for it in items]
        for i, fu in enumerate(as_completed(futs), 1):
            r = fu.result()
            name, rc = r[0], r[1]
            if rc == 0:
                ok += 1
                print(f"  [{label} {i}/{len(items)}] OK   {name}", flush=True)
            else:
                fail += 1
                fails.append((name, r[2] if len(r) > 2 else ""))
                print(f"  [{label} {i}/{len(items)}] FAIL {name}  {r[2] if len(r) > 2 else ''}", flush=True)
    return ok, fail, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", required=True)
    ap.add_argument("--work-root", required=True)
    ap.add_argument("--log-dir", default="")
    ap.add_argument("--jobs", type=int, default=4,
                    help="CPU/GPU 并行任务数（默认 4；6 核机器用 2）")
    ap.add_argument("--tr-jobs", type=int, default=4, help="预热翻译并发")
    ap.add_argument("--tts-jobs", type=int, default=6, help="预热配音并发")
    ap.add_argument("--from", dest="from_stage", default="probe",
                    help="从哪个阶段开始：" + ",".join(STAGES))
    ap.add_argument("--to", dest="to_stage", default="verify",
                    help="跑到哪个阶段结束：" + ",".join(STAGES))
    ap.add_argument("--skip-verify", action="store_true", help="跳过最后的全量验收")
    ap.add_argument("--ignore-gate", action="store_true", help="质检闸失败仍继续合成（不建议）")
    a = ap.parse_args()

    # ---------- 单实例锁（2026-12-19）：同一 work-root 同时只允许一个 pipeline ----------
    # 实测同一命令可能被并发拉起两份：OCR/翻译/合成全做两遍、API 互相拖慢、日志互相覆盖。
    os.makedirs(a.work_root, exist_ok=True)
    _lock = os.path.join(a.work_root, ".pipeline.lock")

    def _pid_alive(pid):
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            code = ctypes.c_ulong(0)
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            k32.CloseHandle(h)
            return bool(ok and code.value == 259)
        except Exception:
            return False

    # 单实例锁（2026-12-22 重写）：改用 Windows 原生文件锁 msvcrt.locking，
    # **锁文件永不删除**。旧实现用 os.remove 释放，长批次里会不断累积删除次数，
    # 撞上沙箱安全守卫阈值（SAFE_DELETE_BULK_CONFIRM_REQUIRED, count=50）后
    # 在 atexit 里抛 SystemExit，把整个 pipeline 的收尾打断。
    # 原生锁：进程崩溃/退出时 OS 自动释放，无需 pid 存活检测。
    import msvcrt
    _lock_fd = os.open(_lock, os.O_CREAT | os.O_RDWR)
    if os.fstat(_lock_fd).st_size == 0:
        os.write(_lock_fd, str(os.getpid()).encode())
    _got = False
    try:
        os.lseek(_lock_fd, 0, os.SEEK_SET)
        msvcrt.locking(_lock_fd, msvcrt.LK_NBLCK, 1)
        _got = True
    except OSError:
        try:
            _old = int((open(_lock, encoding="utf-8").read() or "0").strip())
        except Exception:
            _old = 0
        print(f"[pipeline] 已有实例在跑 (pid={_old})，本次退出，避免重复执行。", flush=True)
        try:
            os.close(_lock_fd)
        except Exception:
            pass
        sys.exit(3)
    if not _got:
        print("[pipeline] 无法获取单实例锁，退出", flush=True)
        sys.exit(3)

    def _release_lock():
        try:
            os.lseek(_lock_fd, 0, os.SEEK_SET)
            msvcrt.locking(_lock_fd, msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        try:
            os.close(_lock_fd)
        except Exception:
            pass

    import atexit
    atexit.register(_release_lock)

    log_dir = a.log_dir or os.path.join(a.work_root, "logs")
    os.makedirs(log_dir, exist_ok=True)
    cache_dir = os.path.join(a.work_root, "prewarm_cache")
    os.makedirs(cache_dir, exist_ok=True)
    env = dict(os.environ)
    env["SD_PREWARM_DIR"] = cache_dir
    env["OMP_NUM_THREADS"] = str(a.jobs)
    env["ORT_NUM_THREADS"] = str(a.jobs)
    # 多进程并行时每进程内 TTS 并发降为 1（jobs>=4 总并发=jobs，避免叠加成 8 路被 edge-tts 限流）
    env.setdefault("TTS_CONCURRENCY", "1" if a.jobs >= 4 else "2")

    cfgs = load_configs(a.configs)
    if not cfgs:
        raise SystemExit(f"配置目录为空: {a.configs}")
    print(f"[pipeline] pid={os.getpid()} 共 {len(cfgs)} 个任务，阶段 {a.from_stage} → {a.to_stage}，并行 {a.jobs}", flush=True)

    si = STAGES.index(a.from_stage) if a.from_stage in STAGES else 0
    ei = STAGES.index(a.to_stage) if a.to_stage in STAGES else len(STAGES) - 1
    run_stages = STAGES[si:ei + 1]

    work_of = lambda cfg: cfg.get("work_dir") or ""
    stem_of = lambda f, cfg: cfg.get("stem") or os.path.splitext(f)[0]

    # ---------- 0 体检 ----------
    if "probe" in run_stages:
        t0 = time.time()
        from common import probe_video
        rows, no_src = [], []
        for f, p, cfg in cfgs:
            src = cfg.get("src")
            if not src or not os.path.exists(src):
                no_src.append(f)
                continue
            info = probe_video(src)
            flags = []
            if not info.get("has_audio", True):
                flags.append("无音轨")
            if info["duration"] > 90:
                flags.append("长视频")
            if (info["width"], info["height"]) not in ((720, 1280), (1280, 720)):
                flags.append(f"非常规源尺寸{info['width']}x{info['height']}")
            rows.append(dict(file=f, w=info["width"], h=info["height"], dur=round(info["duration"], 1), flags=flags))
        for r in rows:
            if r["flags"]:
                print(f"  [体检] {r['file'][:44]} {r['w']}x{r['h']} {r['dur']}s  ⚠ {','.join(r['flags'])}", flush=True)
        json.dump(rows, open(os.path.join(a.work_root, "batch_probe.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print(f"[阶段] 体检完成 {len(rows)} 条，源缺失 {len(no_src)}，耗时 {time.time()-t0:.0f}s", flush=True)
        if no_src:
            print("  源文件缺失:", no_src[:5], flush=True)

    # 需要完整跑的任务列表（源存在）
    valid = [(f, p, c) for f, p, c in cfgs if c.get("src") and os.path.exists(c.get("src", ""))]

    # ---------- 1 预分离 ----------
    if "separate" in run_stages:
        t0 = time.time()
        uniq = {}
        for f, p, cfg in valid:
            if cfg.get("tts", {}).get("keep_bgm", True):
                key = cfg.get("separate_cache") or work_of(cfg)
                uniq[key] = cfg["src"]
        todo = [(k, v) for k, v in uniq.items()
                if not os.path.exists(os.path.join(k, "no_vocals.wav"))]
        if todo:
            pf = os.path.join(log_dir, "pairs.txt")
            with open(pf, "w", encoding="utf-8") as fp:
                for k, v in todo:
                    fp.write(f"{k}\t{v}\n")
            print(f"[阶段] 预分离 {len(todo)}/{len(uniq)} 源片（模型只加载一次）", flush=True)
            rc = call([PY, os.path.join(HERE, "separate.py"), "--pairs-file", pf],
                      os.path.join(log_dir, "separate.log"), env)
            print(f"[阶段] 预分离完成 rc={rc} 耗时 {time.time()-t0:.0f}s", flush=True)
        else:
            print("[阶段] 预分离：全部命中缓存，跳过", flush=True)

    # ---------- 2 切句（prepare --ocr-only） ----------
    if "ocr" in run_stages:
        t0 = time.time()
        # 同源共享（2026-12-22）：同一源片的多语种任务只做一次「归一化+locate+OCR」，
        # 其余任务硬链接 normalized.mp4、复制 layout.json/segments.json（内容逐字节一致）。
        all_groups = {}
        for it in valid:
            cfg = it[2]
            all_groups.setdefault(cfg.get("separate_cache") or work_of(cfg), []).append(it)
        groups = [v for v in all_groups.values()
                  if any(not os.path.exists(os.path.join(work_of(it[2]), "segments.json")) for it in v)]
        n_todo = sum(len(v) for v in groups)

        def do_ocr(members):
            lead = next((it for it in members
                         if os.path.exists(os.path.join(work_of(it[2]), "segments.json"))), members[0])
            lf, lp, lcfg = lead
            lwd = work_of(lcfg)
            rc = 0
            if not os.path.exists(os.path.join(lwd, "segments.json")):
                lg = os.path.join(log_dir, f"ocr_{stem_of(lf, lcfg)}.log")
                rc = call([PY, os.path.join(HERE, "prepare.py"), "--base", lp, "--ocr-only"], lg, env)
            if rc != 0:
                return stem_of(lf, lcfg), rc, f"OCR rc={rc}"
            for it in members:
                f, p, cfg = it
                wd = work_of(cfg)
                if os.path.abspath(wd) == os.path.abspath(lwd):
                    continue
                os.makedirs(wd, exist_ok=True)
                for name, is_link in (("normalized.mp4", True), ("layout.json", False), ("segments.json", False)):
                    src = os.path.join(lwd, name)
                    dst = os.path.join(wd, name)
                    if os.path.exists(dst) or not os.path.exists(src):
                        continue
                    if is_link:
                        try:
                            os.link(src, dst)
                        except OSError:
                            shutil.copy2(src, dst)
                    else:
                        tmp = dst + f".{os.getpid()}.tmp"
                        shutil.copy2(src, tmp)
                        os.replace(tmp, dst)
            return stem_of(lf, lcfg), 0, ""

        print(f"[阶段] 切句 OCR：{len(groups)} 个源（{n_todo} 个任务，已缓存 {len(valid)-n_todo}）", flush=True)
        ok, fail, fails = run_parallel(groups, do_ocr, a.jobs, "OCR")
        print(f"[阶段] 切句完成 ok={ok} fail={fail} 耗时 {time.time()-t0:.0f}s", flush=True)
        if fail:
            print("  OCR 失败:", [x[0] for x in fails][:10], flush=True)

    # ---------- 3 预热翻译 ----------
    if "prewarm_tr" in run_stages:
        t0 = time.time()
        lg = os.path.join(log_dir, "prewarm_translate.log")
        rc = call([PY, os.path.join(HERE, "prewarm.py"), "--stage", "translate",
                   "--configs", a.configs, "--jobs", str(a.tr_jobs), "--cache-dir", cache_dir], lg, env)
        print(f"[阶段] 预热翻译 rc={rc} 耗时 {time.time()-t0:.0f}s（明细见 {lg}）", flush=True)

    # ---------- 4 正式 prepare（翻译命中缓存 + 打码区/音色/config） ----------
    if "prepare" in run_stages:
        t0 = time.time()
        tasks = [it for it in valid if os.path.exists(os.path.join(work_of(it[2]), "segments.json"))]

        def do_prep(it):
            f, p, cfg = it
            lg = os.path.join(log_dir, f"prep_{stem_of(f, cfg)}.log")
            rc = call([PY, os.path.join(HERE, "prepare.py"), "--base", p], lg, env)
            return stem_of(f, cfg), rc, ""

        print(f"[阶段] 正式 prepare：{len(tasks)} 个任务", flush=True)
        ok, fail, fails = run_parallel(tasks, do_prep, a.jobs, "PREP")
        print(f"[阶段] prepare 完成 ok={ok} fail={fail} 耗时 {time.time()-t0:.0f}s", flush=True)
        if fail:
            print("  prepare 失败:", [x[0] for x in fails][:10], flush=True)

    # ---------- 5 预热配音 ----------
    if "prewarm_tts" in run_stages:
        t0 = time.time()
        lg = os.path.join(log_dir, "prewarm_tts.log")
        rc = call([PY, os.path.join(HERE, "prewarm.py"), "--stage", "tts",
                   "--configs", a.configs, "--jobs", str(a.tts_jobs), "--cache-dir", cache_dir], lg, env)
        print(f"[阶段] 预热配音 rc={rc} 耗时 {time.time()-t0:.0f}s（明细见 {lg}）", flush=True)

    # ---------- 6 出片前质检闸（只看 config，不看 schedule） ----------
    if "gate" in run_stages:
        t0 = time.time()
        lg = os.path.join(log_dir, "gate.log")
        rc = call([PY, os.path.join(HERE, "qc_report.py"), "--work-root", a.work_root, "--no-schedule"], lg, env)
        gate_txt = open(lg, encoding="utf-8", errors="ignore").read() if os.path.exists(lg) else ""
        print(f"[阶段] 质检闸 rc={rc} 耗时 {time.time()-t0:.0f}s", flush=True)
        if rc != 0:
            bad_lines = [l for l in gate_txt.splitlines() if "⚠" in l]
            print("  质检未通过的任务：", flush=True)
            for l in bad_lines[:15]:
                print("   ", l, flush=True)
            if not a.ignore_gate:
                print("[中止] 质检闸未通过，未进入合成。处理后可 --from gate 继续。", flush=True)
                sys.exit(2)

    # ---------- 7 合成（直接用已生成的 config.json，不再重复 prepare） ----------
    if "compose" in run_stages:
        t0 = time.time()
        done_dir = os.path.join(a.work_root, "done")
        os.makedirs(done_dir, exist_ok=True)
        tasks = []
        for f, p, cfg in valid:
            wd = work_of(cfg)
            gen = os.path.join(wd, "config.json")
            if not os.path.exists(gen):
                print(f"  [跳过] {stem_of(f, cfg)}: 无 config.json（prepare 未完成）", flush=True)
                continue
            if os.path.exists(os.path.join(done_dir, stem_of(f, cfg) + ".done")):
                continue
            tasks.append((f, p, cfg, gen))

        def do_compose(it):
            f, p, cfg, gen = it
            name = stem_of(f, cfg)
            lg = os.path.join(log_dir, f"run_{name}.log")
            rc = call([PY, os.path.join(HERE, "run.py"), "--config", gen, "--variant", "both"], lg, env)
            if rc == 0:
                open(os.path.join(done_dir, name + ".done"), "w").write("ok")
            return name, rc, ""

        print(f"[阶段] 合成：{len(tasks)} 个任务（已完成跳过）", flush=True)
        ok, fail, fails = run_parallel(tasks, do_compose, a.jobs, "RUN")
        print(f"[阶段] 合成完成 ok={ok} fail={fail} 耗时 {time.time()-t0:.0f}s", flush=True)
        if fail:
            print("  合成失败:", [x[0] for x in fails][:10], flush=True)

    # ---------- 8 全量验收 ----------
    verify_rc = 0
    if "verify" in run_stages and not a.skip_verify:
        t0 = time.time()
        lg = os.path.join(log_dir, "verify_all.log")
        rc = call([PY, os.path.join(HERE, "verify_batch.py"), "--configs", a.configs,
                   "--work-root", a.work_root, "--jobs", str(a.jobs)], lg, env)
        verify_rc = rc
        print(f"[阶段] 全量验收 rc={rc} 耗时 {time.time()-t0:.0f}s（明细见 {lg}）", flush=True)
        try:
            tail = open(lg, encoding="utf-8", errors="ignore").read().splitlines()[-6:]
            for l in tail:
                print("   ", l, flush=True)
        except Exception:
            pass

    print(f"[pipeline] 完成。验收 rc={verify_rc}", flush=True)
    sys.exit(verify_rc if verify_rc else 0)


if __name__ == "__main__":
    main()
