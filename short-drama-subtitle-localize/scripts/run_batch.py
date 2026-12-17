# -*- coding: utf-8 -*-
"""批量调度：N 路并行跑 run.py，单条失败不影响其他，已完成自动跳过。
用法：
  python run_batch.py --configs <config目录> --work-root <根> --log-dir <日志> --jobs 3
"""
import argparse, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run_one(cfg, work_root, log_dir, variant, extra_env):
    stem = os.path.splitext(os.path.basename(cfg))[0]
    marker = os.path.join(work_root, "done", stem + ".done")
    if os.path.exists(marker):
        return stem, 0, "SKIP"
    os.makedirs(log_dir, exist_ok=True)
    log = os.path.join(log_dir, "run_" + stem + ".log")
    t0 = time.time()
    env = dict(os.environ)
    env.update(extra_env)
    with open(log, "w", encoding="utf-8", errors="ignore") as lf:
        p = subprocess.run([PY, os.path.join(HERE, "run.py"), "--config", cfg,
                            "--prepare", "--variant", variant],
                           stdout=lf, stderr=subprocess.STDOUT, env=env)
    dt = time.time() - t0
    if p.returncode == 0:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        open(marker, "w", encoding="utf-8").write("ok")
    return stem, p.returncode, f"{dt:.0f}s"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", required=True)
    ap.add_argument("--work-root", required=True)
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--variant", default="both")
    ap.add_argument("--threads", type=int, default=2, help="每条进程的 OMP 线程数")
    a = ap.parse_args()

    cfgs = sorted(os.path.join(a.configs, f) for f in os.listdir(a.configs) if f.endswith(".json"))
    print(f"共 {len(cfgs)} 条，{a.jobs} 路并行，每条 {a.threads} 线程", flush=True)
    extra_env = {"OMP_NUM_THREADS": str(a.threads), "ORT_NUM_THREADS": str(a.threads)}
    ok = fail = skip = 0
    fails = []
    t_all = time.time()
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(run_one, c, a.work_root, a.log_dir, a.variant, extra_env): c for c in cfgs}
        for i, fu in enumerate(as_completed(futs), 1):
            stem, rc, info = fu.result()
            if info == "SKIP":
                skip += 1
                print(f"[{i}/{len(cfgs)}] SKIP {stem}", flush=True)
            elif rc == 0:
                ok += 1
                print(f"[{i}/{len(cfgs)}] OK   {stem}  {info}", flush=True)
            else:
                fail += 1
                fails.append(stem)
                print(f"[{i}/{len(cfgs)}] FAIL {stem}  {info}", flush=True)
    print(f"\n总耗时 {(time.time()-t_all)/60:.1f} 分钟  完成 ok={ok} fail={fail} skip={skip}", flush=True)
    if fails:
        print("失败:", fails, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
