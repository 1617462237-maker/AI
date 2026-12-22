# -*- coding: utf-8 -*-
"""测成片/原片尾部静帧时长（判断"结尾停顿过长"用）

用法: python static_tail.py <video> [tail_seconds=15]
口径: 取尾部若干秒，10fps 缩到 32x18 灰度，相邻帧平均绝对差 <2.0 灰阶视为静止；
     从最后一帧往前数连续静止帧，即为尾部静帧时长。
实测: 易创成片带"后续免费看"片尾卡时约 2.1s；不带片尾卡时 ≈0.1s；原片结尾多为 0~0.6s。
"""
import subprocess
import sys

W, H, FPS = 32, 18, 10
THRESH = 3.0

path = sys.argv[1]
tail = float(sys.argv[2]) if len(sys.argv) > 2 else 15.0

raw = subprocess.run(
    ["ffmpeg", "-v", "error", "-sseof", "-%s" % tail, "-i", path,
     "-vf", "fps=%d,scale=%d:%d,format=gray" % (FPS, W, H),
     "-f", "rawvideo", "-pix_fmt", "gray", "-"],
    capture_output=True).stdout
size = W * H
n = len(raw) // size
frames = [raw[i * size:(i + 1) * size] for i in range(n)]
dur = float(subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
    capture_output=True, text=True).stdout.strip())


def diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / float(size)


if n < 2:
    print("%s dur=%.2f 取帧失败" % (path.split("/")[-1], dur))
    raise SystemExit(1)

# 从尾部往前找最近一次真正运动（相邻帧差异 >= THRESH），它之后的帧都算静止。
# 末尾 2~3 帧常有淡出/黑帧跳变，跳过不看，否则会误判成 0。
diffs = [diff(frames[i], frames[i - 1]) for i in range(1, n)]
last_motion = 0
for i in range(len(diffs) - 3, -1, -1):
    if diffs[i] >= THRESH:
        last_motion = i + 1          # 第 i 个差异对应帧 i+1 相对帧 i
        break
static = (n - 1) - last_motion

print("%s dur=%.2f 尾部静帧≈%.2fs (%dfps, 阈值<%.1f)" % (
    path.split("/")[-1], dur, static / float(FPS), FPS, THRESH))
