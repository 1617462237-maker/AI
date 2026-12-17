# -*- coding: utf-8 -*-
"""易创任务状态轮询。
用法: python poll_task.py <task_id> [最大次数=90] [间隔秒=20] [目标状态CSV] [jwt.txt路径]
目标状态默认 awaiting_storyboard,awaiting_generation,awaiting_review,success,failed,cancelled
到达目标状态时把完整任务快照写入 task_state.json（当前工作目录）。
"""
import json
import os
import sys
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
SPACE = os.path.dirname(BASE)
JWT_PATH = sys.argv[5] if len(sys.argv) > 5 else os.path.join(SPACE, 'jwt.txt')
_t = open(JWT_PATH, encoding='utf-8').read().strip()
if _t.startswith('Bearer '):
    _t = _t[7:]
JWT = 'Bearer ' + _t
TASK_ID = sys.argv[1]
MAX_POLLS = int(sys.argv[2]) if len(sys.argv) > 2 else 90
INTERVAL = int(sys.argv[3]) if len(sys.argv) > 3 else 20
TARGETS = sys.argv[4].split(',') if len(sys.argv) > 4 else [
    'awaiting_storyboard', 'awaiting_generation', 'awaiting_review', 'success', 'failed', 'cancelled']

url = f"https://ec.adsl.cn/prod-api/task/{TASK_ID}"
last_sig = None
for i in range(MAX_POLLS):
    req = urllib.request.Request(url, headers={"Authorization": JWT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        print(f"[{i}] 请求失败: {e}", flush=True)
        time.sleep(INTERVAL)
        continue
    if d.get('code') != 200:
        print(f"[{i}] 接口异常: {d.get('msg')}", flush=True)
        time.sleep(INTERVAL)
        continue
    data = d.get('data', {})
    status = data.get('status')
    progress = data.get('progress')
    step = data.get('currentStep')
    sig = (status, progress, step)
    if sig != last_sig:
        print(f"[{i}] status={status} progress={progress} step={step}", flush=True)
        last_sig = sig
    if status in TARGETS:
        with open(os.path.join(os.getcwd(), 'task_state.json'), 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        print(f"DONE status={status}", flush=True)
        sys.exit(0)
    time.sleep(INTERVAL)
print("TIMEOUT", flush=True)
sys.exit(2)
