# -*- coding: utf-8 -*-
"""批循环 —— 端原生skill 专用（替代每次临时复制 watch_x.py）。

循环跑「裁剪 → 收尾」直到这一批全部完成（hold 的不算），或者超时退出。
任务表状态驱动、可断点续跑：中断后重跑同一条命令即可，已完成的跳过，不会重复推送。

用法：
  python scripts/run_batch.py --tasks tasks_x.json --root "/海外漫剧/端原生原片/网眼/261229AI/" \
      --port-base 8760 --workers 4 --crop-workers 2
  python scripts/run_batch.py --tasks tasks_a.json tasks_b.json --root ... --timeout-hours 8
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(HERE, "pipeline.py")


def log(m):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)


def done_count(paths):
    ok = 0
    total = 0
    for p in paths:
        try:
            tasks = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for t in tasks:
            if t.get("hold"):
                continue
            total += 1
            if (t.get("finish") or {}).get("nums_ok"):
                ok += 1
    return ok, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", nargs="+", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--port-base", type=int, default=8760)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--crop-workers", type=int, default=2)
    ap.add_argument("--crop-budget", type=float, default=180)
    ap.add_argument("--finish-budget", type=float, default=900)
    ap.add_argument("--timeout-hours", type=float, default=8)
    ap.add_argument("--log", default=None)
    ap.add_argument("--no-sub-dir", action="store_true", help="目录已手工建好时用（默认用 subDir 自动建）")
    a = ap.parse_args()

    log_path = a.log or (os.path.join(os.path.dirname(os.path.abspath(a.tasks[0])),
                                      "batch_%s_pipeline.log" % time.strftime("%m%d_%H%M")))
    end = time.time() + a.timeout_hours * 3600
    while time.time() < end:
        for tf in a.tasks:
            subprocess.run([sys.executable, PIPE, "--tasks", tf, "--phase", "crop",
                            "--budget", str(a.crop_budget), "--crop-workers", str(a.crop_workers),
                            "--port-base", str(a.port_base), "--log", log_path])
        for tf in a.tasks:
            cmd = [sys.executable, PIPE, "--tasks", tf, "--phase", "finish",
                   "--budget", str(a.finish_budget), "--root", a.root,
                   "--workers", str(a.workers), "--log", log_path]
            if not a.no_sub_dir:
                cmd.append("--sub-dir")
            subprocess.run(cmd)
        ok, total = done_count(a.tasks)
        log("守候轮：完成 %d / %d" % (ok, total))
        if total and ok >= total:
            break
        time.sleep(120)
    ok, total = done_count(a.tasks)
    log("结束：完成 %d / %d（日志 %s）" % (ok, total, log_path))
    return 0 if (total and ok >= total) else 1


if __name__ == "__main__":
    sys.exit(main())
