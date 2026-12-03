# -*- coding: utf-8 -*-
"""本机进度推送器（v12，2026-12-03）。

把本机 reports/progress.json 实时推送到线上部署的「TikTok 清理监控台」：
  - 线上服务: https://tiktok-clean-dashboard.app.workbuddy.host
  - 推送入口: POST /api/push?sharecode=...&token=...（token 防误写）
  - 每 3 秒检查一次；内容变化立即推送，无变化每 30 秒也推一次心跳
  - 推送失败自动重试，不退出

用法：
    python progress_pusher.py
（清理任务与进度面板服务跑不跑都无所谓，本推送器独立常驻。）
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

PUSH_URL = "https://tiktok-clean-dashboard.app.workbuddy.host/api/push?sharecode=47YIK42VFL&token=tkclean-2026-live"
LOCAL_PROGRESS = Path(r"C:/Users/HP/.workbuddy/tiktok-cleaner/reports/progress.json")
INTERVAL_S = 3          # 检查间隔
HEARTBEAT_S = 30        # 无变化时的强制心跳间隔


def push(raw_text: str) -> bool:
    req = urllib.request.Request(
        PUSH_URL,
        data=raw_text.encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status == 200


def main():
    print(f"[pusher] 启动。监控文件: {LOCAL_PROGRESS}", flush=True)
    print(f"[pusher] 推送目标: {PUSH_URL.split('?')[0]}", flush=True)
    last_sig = None          # 上次成功推送的内容
    last_beat = 0.0          # 上次心跳时间
    fails = 0
    while True:
        try:
            raw = None
            if LOCAL_PROGRESS.exists():
                raw = LOCAL_PROGRESS.read_text(encoding="utf-8").strip()
            now = time.time()
            if raw and (raw != last_sig or now - last_beat >= HEARTBEAT_S):
                json.loads(raw)  # 校验是合法 JSON 再推
                push(raw)
                if raw != last_sig:
                    print(f"[pusher] {time.strftime('%H:%M:%S')} 已推送进度（{len(raw)} 字节）", flush=True)
                last_sig = raw
                last_beat = now
                fails = 0
        except Exception as e:
            fails += 1
            if fails % 10 == 1:
                print(f"[pusher] 推送失败（连续 {fails} 次）: {e}", flush=True)
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    main()
