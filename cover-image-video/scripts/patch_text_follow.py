# -*- coding: utf-8 -*-
"""镂空文字跟随画面运动贴字：文字全程保留、随画面运动（用户认可版本，无特效）。

背景: 图生视频模型常在中后段把封面文字扭曲/裁出画面。本脚本把镂空文字层
（extract_text_layer.py 产出）贴回成片，并让文字跟随画面运动（平移+旋转+缩放），
同时逐帧 inpaint 修复模型留下的漂移残迹——文字看起来是画面原生的一部分。

用法:
    python patch_text_follow.py --raw <原片> --cover <封面.jpg> \
        --text-png <text_only.png> --box 27,1071,690,1265 --out <成片.mp4>

自动探测: 未指定 --ref-t/--start-patch 时，用 OCR 每 0.2s 扫描全片定位文字
消失时刻 first_miss；ref_t = first_miss - 0.2（文字最后完整时刻），
start_patch = ref_t。自动探测不可靠时用 --ref-t/--start-patch 手动覆盖。

健壮性（已针对变焦/景深虚化镜头验证）:
    - 运动估计可靠性评估: 可靠样本(ORB good>=80 且参数合理)不足一半时，
      贴字自动退回"原位稳定"模式（文字固定在封面原位，不追垃圾运动）。
    - 残迹修复与运动解耦: 逐帧对原片 OCR，凡非基线文字（模型扭曲残迹，
      如碎裂成"姆考母来"之类）直接纳入 inpaint mask，不依赖运动映射定位。

关键参数（已验证经验值，必要时微调）:
    --base-scale 0.85  基线缩放：给"完整可见"clamp 让出活动空间（文字块近全宽时必设 <1）
    --k-follow   0.6   跟随系数：位移/缩放取真实运动的比例
    --ema-a      0.30  帧间EMA平滑：把模型瞬间跳变转成约1s缓动

依赖: opencv-python, numpy, rapidocr-onnxruntime, ffmpeg/ffprobe
注意: cv2 中文路径必须 np.fromfile/imencode 读写；warpAffine 显式加
      cv2.WARP_INVERSE_MAP（矩阵按 dst->src 逆映射构造，4.x/5.x 行为一致）。
"""
import argparse
import difflib
import json
import string
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

import visual_text  # noqa: F401  (同目录共享模块：艺术字视觉白字带检测)

W, H = 720, 1280
FPS = 30


# ---------- 工具 ----------
def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def imread(path):
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise FileNotFoundError(str(path))
    return cv2.imdecode(data, cv2.IMREAD_UNCHANGED)


def get_ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def ocr_boxes(path):
    engine = get_ocr_engine()
    result, _ = engine(str(path))
    out = []
    if result:
        for box, txt, conf in result:
            out.append((str(txt).strip(), float(conf)))
    return out


def norm(text):
    keep = [c for c in text.lower() if c not in string.whitespace + string.punctuation]
    return ''.join(keep)


def build_baseline(cover_path):
    hits = ocr_boxes(cover_path)
    return [norm(h[0]) for h in hits if len(norm(h[0])) >= 3]


def is_base(txt, baseline):
    nt = norm(txt)
    if len(nt) < 3:
        return False
    for b in baseline:
        if nt in b or b in nt:
            return True
        if difflib.SequenceMatcher(None, nt, b).ratio() >= 0.55:
            return True
    return False


def probe_duration(video):
    out = run(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(video)], check=True)
    return float(json.loads(out.stdout)['format']['duration'])


def grab(video, t, out_path):
    run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', '%.3f' % t, '-i', str(video),
         '-frames:v', '1', '-q:v', '2', str(out_path)], check=True)
    return imread(out_path)


# ---------- 自动探测文字消失时刻 ----------
def auto_probe(raw, baseline, dur, tmp):
    """每 0.2s OCR 扫描 1.0s..片尾，找第一个"文字消失"时刻。"""
    print('[0] OCR 精扫定位文字消失时刻')
    first_miss = None
    t = 1.0
    while t < dur - 0.1:
        f = tmp / ('probe_%d.jpg' % int(round(t * 10)))
        grab(raw, t, f)
        res = ocr_boxes(f)
        found = any(is_base(h[0], baseline) for h in res)
        print('    %.1fs -> 基线文字%s' % (t, '在' if found else '消失'))
        if not found and first_miss is None:
            # 连续两帧确认，避免单帧误检
            t2 = min(t + 0.2, dur - 0.15)
            f2 = tmp / ('probe_%d.jpg' % int(round(t2 * 10)))
            grab(raw, t2, f2)
            res2 = ocr_boxes(f2)
            if not any(is_base(h[0], baseline) for h in res2):
                first_miss = t
                break
            t = t2
        t += 0.2
    if first_miss is None:
        print('    WARN: 全片文字均在（无需贴字）；仍将按片尾前0.2s开始贴字保证全程保留')
        first_miss = max(1.2, dur - 0.2)
    ref_t = max(0.2, first_miss - 0.2)
    print('    文字消失时刻=%.2fs -> ref_t=%.2fs start_patch=%.2fs' % (first_miss, ref_t, ref_t))
    return ref_t, ref_t


# ---------- 阶段1：离线运动估计 ----------
def estimate_motion(raw, ref_t, start_patch, dur, tmp):
    print('[1] 估计后段画面运动（参考 %.1fs）' % ref_t)
    ref_gray = cv2.cvtColor(grab(raw, ref_t, tmp / 'ref.png'), cv2.COLOR_BGR2GRAY)
    roi_ref = ref_gray[:768, :]
    orb = cv2.ORB_create(4000)
    kp_r, des_r = orb.detectAndCompute(ref_gray, None)

    def plausible(M):
        """运动参数合理性：短剧封面运镜在 0.1s 步长下缩放/旋转/位移都是小量。"""
        a, b = float(M[0, 0]), float(M[0, 1])
        s, th = float(np.hypot(a, b)), float(np.arctan2(b, a))
        dx, dy = float(M[0, 2]), float(M[1, 2])
        return (0.7 <= s <= 1.4) and (abs(th) <= 0.35) and (abs(dx) <= 300) and (abs(dy) <= 300)

    samples = []
    t = start_patch
    while t <= dur - 0.05:
        cur = grab(raw, t, tmp / ('m_%.2f.png' % t))
        cur_gray = cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY)
        kp_c, des_c = orb.detectAndCompute(cur_gray, None)
        M = None
        n_match = 0
        if des_c is not None and len(kp_c) >= 5:
            bf = cv2.BFMatcher(cv2.NORM_HAMMING)
            ms = bf.knnMatch(des_r, des_c, k=2)
            good = [m for m, n in ms if m.distance < 0.78 * n.distance]
            n_match = len(good)
            if len(good) >= 80:
                p1 = np.float32([kp_r[m.queryIdx].pt for m in good])
                p2 = np.float32([kp_c[m.trainIdx].pt for m in good])
                est, _inl = cv2.estimateAffinePartial2D(p1, p2, method=cv2.RANSAC)
                M = est
        prev = samples[-1][1] if samples else None
        if M is None or not plausible(M):
            # 兜底：相位相关估计平移，位移相对上一帧限幅，缩放/旋转沿用上一帧
            (dx, dy), _ = cv2.phaseCorrelate(np.float32(cur_gray[:768, :]),
                                             np.float32(roi_ref))
            if prev is None:
                prev = np.array([[1, 0, 0], [0, 1, 0]], np.float64)
            M = prev.copy()
            dx = float(np.clip(dx, prev[0, 2] - 150, prev[0, 2] + 150))
            dy = float(np.clip(dy, prev[1, 2] - 150, prev[1, 2] + 150))
            M[0, 2] = dx
            M[1, 2] = dy
        a, b = float(M[0, 0]), float(M[0, 1])
        s = float(np.hypot(a, b))
        th = float(np.arctan2(b, a))
        samples.append((t, M, s, th, float(M[0, 2]), float(M[1, 2]), n_match))
        print('    t=%.2f s=%.4f rot=%.3fdeg t=(%+.1f,%+.1f) match=%d'
              % (t, s, np.degrees(th), M[0, 2], M[1, 2], n_match))
        t += 0.1

    # 可靠性评估：排除首帧自匹配（ref 对自身），可靠样本不足一半说明镜头运动不可估
    # （快速变焦/景深虚化/内容突变），贴字退回"原位稳定"模式，避免跟随垃圾运动。
    reliable = sum(1 for s_ in samples[1:] if s_[6] >= 80 and plausible(s_[1]))
    n_others = max(1, len(samples) - 1)
    if reliable < 0.5 * n_others:
        print('    WARN: 可靠运动样本占比 %.0f%%（<50%%），镜头运动不可估，贴字退回原位稳定模式'
              % (100.0 * reliable / n_others))
        sm = [(tt, 1.0, 0.0, 0.0, 0.0) for tt, *_ in samples]
        print('    平滑完成，样本数:', len(sm), '（全部身份变换）')
        return sm

    # 时间平滑（boxcar 7）
    half = 3
    sm = []
    for i, (tt, _M, s, th, dx, dy, _nm) in enumerate(samples):
        lo, hi = max(0, i - half), min(len(samples), i + half + 1)
        ss = [samples[j][2] for j in range(lo, hi)]
        ths = [samples[j][3] for j in range(lo, hi)]
        dxs = [samples[j][4] for j in range(lo, hi)]
        dys = [samples[j][5] for j in range(lo, hi)]
        sm.append((tt, float(np.mean(ss)), float(np.mean(ths)),
                   float(np.mean(dxs)), float(np.mean(dys))))
    print('    平滑完成，样本数:', len(sm))
    return sm


def interp_params(sm, tt):
    """线性插值得到 t 时刻的 (s, theta, dx, dy)。"""
    if tt <= sm[0][0]:
        return sm[0][1], sm[0][2], sm[0][3], sm[0][4]
    if tt >= sm[-1][0]:
        return sm[-1][1], sm[-1][2], sm[-1][3], sm[-1][4]
    for k in range(len(sm) - 1):
        t0, t1 = sm[k][0], sm[k + 1][0]
        if t0 <= tt <= t1:
            w = (tt - t0) / (t1 - t0)
            return tuple((1 - w) * sm[k][j] + w * sm[k + 1][j] for j in range(1, 5))
    return sm[-1][1], sm[-1][2], sm[-1][3], sm[-1][4]


# ---------- 阶段2：流式合成 ----------
def composite(raw, out, text_png, box, sm, start_patch, base_scale, k_follow, ema_a, baseline,
              bands=None):
    print('[2] 逐帧合成（跟随运动贴字 + 残迹修复）')
    X0, Y0, X1, Y1 = box
    timg = imread(text_png)
    if timg.shape[2] != 4:
        sys.exit('FATAL: 文字层不是 RGBA')
    text_h, text_w = timg.shape[:2]
    a128 = (timg[:, :, 3] > 128).astype(np.uint8)
    print('    文字层: %dx%d' % (text_w, text_h))

    ocr_eng = get_ocr_engine()  # 复用一个引擎做逐帧残迹 OCR

    c0x, c0y = (X0 + X1) / 2.0, (Y0 + Y1) / 2.0
    ema_s, ema_x, ema_y = 1.0, c0x, c0y  # 起点=原文字原位全尺寸

    proc_in = subprocess.Popen(
        ['ffmpeg', '-hide_banner', '-v', 'error', '-i', str(raw),
         '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
        stdout=subprocess.PIPE)
    proc_out = subprocess.Popen(
        ['ffmpeg', '-hide_banner', '-v', 'error', '-y',
         '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', '%dx%d' % (W, H), '-r', str(FPS), '-i', '-',
         '-i', str(raw),
         '-map', '0:v', '-map', '1:a',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p',
         '-c:a', 'copy', '-shortest', str(out)],
        stdin=subprocess.PIPE)

    frame_size = W * H * 3
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    i = 0
    patched = 0
    while True:
        buf = proc_in.stdout.read(frame_size)
        if len(buf) < frame_size:
            break
        frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
        t = i / FPS
        if t >= start_patch:
            s, th, dx, dy = interp_params(sm, t)
            cosT, sinT = np.cos(th), np.sin(th)

            # --- 残迹修复框：参考框四角经真实运动矩阵映射到当前帧 ---
            corners = np.float32([[X0, Y0], [X1, Y0], [X0, Y1], [X1, Y1]])
            A_full = np.array([[s * cosT, -s * sinT, dx],
                               [s * sinT, s * cosT, dy]], np.float64)
            mapped = cv2.transform(corners.reshape(1, -1, 2), A_full).reshape(-1, 2)
            bx0 = int(np.clip(np.floor(mapped[:, 0].min()), 0, W - 1))
            by0 = int(np.clip(np.floor(mapped[:, 1].min()), 0, H - 1))
            bx1 = int(np.clip(np.ceil(mapped[:, 0].max()), 1, W))
            by1 = int(np.clip(np.ceil(mapped[:, 1].max()), 1, H))

            # --- 贴字参数：基线缩放 + 跟随系数 + 帧间 EMA 缓动 ---
            # 文字块近全宽时全量跟随会被"完整可见"clamp 吞掉位移（视觉=静止），
            # 故 BASE_SCALE 缩小基线让出活动空间、运动取 K_FOLLOW 比例、
            # EMA 把模型瞬间跳变转为约1s平滑缓动。
            s_max = min((W - 8) / text_w, (H - 8) / text_h)
            s_app = np.clip(base_scale * (1.0 + k_follow * (s - 1.0)), base_scale, s_max)
            c1x = c0x + k_follow * dx
            c1y = c0y + k_follow * dy
            hw, hh = text_w * s_app / 2.0, text_h * s_app / 2.0
            c1x = np.clip(c1x, hw + 4, W - hw - 4)
            c1y = np.clip(c1y, hh + 4, H - hh - 4)
            s_app = ema_a * s_app + (1.0 - ema_a) * ema_s
            c1x = ema_a * c1x + (1.0 - ema_a) * ema_x
            c1y = ema_a * c1y + (1.0 - ema_a) * ema_y
            ema_s, ema_x, ema_y = s_app, c1x, c1y
            lc0x, lc0y = text_w / 2.0, text_h / 2.0
            # warpAffine 的 M 是 dst->src 逆映射：dst 点 (c1x,c1y) 采样 src 图层中心 (lc0x,lc0y)
            inv_s = 1.0 / s_app
            M_app = np.array([[cosT * inv_s, sinT * inv_s,
                               lc0x - (cosT * c1x + sinT * c1y) * inv_s],
                              [-sinT * inv_s, cosT * inv_s,
                               lc0y - (-sinT * c1x + cosT * c1y) * inv_s]], np.float64)

            # --- 修复 mask：白高亮残迹 ∪ 该处原生文字 alpha 区域 ---
            mask_full = np.zeros((H, W), np.uint8)
            if bands:
                # 艺术字回退：残迹检测限定在各白字带框（经真实运动矩阵映射后）内，
                # 避免 union 框中部非文字白色元素(衣服/高光)被误修复
                for (gx0, gy0, gx1, gy1) in bands:
                    gc = np.float32([[gx0, gy0], [gx1, gy0], [gx0, gy1], [gx1, gy1]])
                    gm = cv2.transform(gc.reshape(1, -1, 2), A_full).reshape(-1, 2)
                    mx0 = int(np.clip(np.floor(gm[:, 0].min()), 0, W - 1))
                    my0 = int(np.clip(np.floor(gm[:, 1].min()), 0, H - 1))
                    mx1 = int(np.clip(np.ceil(gm[:, 0].max()), 1, W))
                    my1 = int(np.clip(np.ceil(gm[:, 1].max()), 1, H))
                    sub = frame[my0:my1, mx0:mx1]
                    hsv_sub = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
                    mask_full[my0:my1, mx0:mx1] = (
                        (hsv_sub[:, :, 2] >= 140) & (hsv_sub[:, :, 1] <= 150)).astype(np.uint8)
            else:
                box_crop = frame[by0:by1, bx0:bx1]
                hsv = cv2.cvtColor(box_crop, cv2.COLOR_BGR2HSV)
                white = ((hsv[:, :, 2] >= 140) & (hsv[:, :, 1] <= 150)).astype(np.uint8)
                mask_full[by0:by1, bx0:bx1] = white

            # --- OCR 辅助残迹定位：原片当前帧里的非基线文字（模型扭曲残迹），
            #     与运动估计解耦——残迹无论漂到哪都能被盖住（如变焦镜头的碎裂文字）---
            res_raw, _ = ocr_eng(frame)
            if res_raw:
                for ob, txt, conf in res_raw:
                    nt = norm(str(txt).strip())
                    if len(nt) < 2 or float(conf) < 0.55 or is_base(txt, baseline):
                        continue
                    xs = [p[0] for p in ob]
                    ys = [p[1] for p in ob]
                    ox0, oy0 = int(min(xs)) - 8, int(min(ys)) - 8
                    ox1, oy1 = int(max(xs)) + 8, int(max(ys)) + 8
                    if oy0 < Y0 - 380:  # 封面文字残迹只可能在文字带附近，避开画面上半部背景误检
                        continue
                    cv2.rectangle(mask_full, (ox0, oy0), (ox1, oy1), 1, -1)
            inv_sf = 1.0 / s
            M_a = np.array([[cosT * inv_sf, sinT * inv_sf,
                             -X0 - (cosT * dx + sinT * dy) * inv_sf],
                            [-sinT * inv_sf, cosT * inv_sf,
                             -Y0 - (-sinT * dx + cosT * dy) * inv_sf]], np.float64)
            # OpenCV 5.x 默认语义为正向矩阵(src->dst)；本脚本 M 按 dst->src 逆映射构造，
            # 必须显式加 WARP_INVERSE_MAP（4.x 下该 flag 语义一致，同样适用）。
            warped_a128 = cv2.warpAffine(a128, M_a, (W, H),
                                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                         borderValue=0)
            mask_full = cv2.bitwise_or(mask_full, warped_a128)
            mask_full = cv2.dilate(mask_full, kernel, iterations=1)

            repaired = cv2.inpaint(frame, mask_full, 5, cv2.INPAINT_TELEA)

            # --- 贴字：warp 文字层后 alpha 混合 ---
            warped_rgba = cv2.warpAffine(timg, M_app, (W, H),
                                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                         borderValue=(0, 0, 0, 0))
            wa = (warped_rgba[:, :, 3].astype(np.float32) / 255.0)[..., None]
            wrgb = warped_rgba[:, :, :3].astype(np.float32)
            bg = repaired.astype(np.float32)
            frame = (wrgb * wa + bg * (1.0 - wa)).astype(np.uint8)
            patched += 1
        proc_out.stdin.write(frame.tobytes())
        i += 1
    proc_out.stdin.close()
    proc_out.wait()
    proc_in.terminate()
    print('    处理帧数: %d，其中修复贴字帧: %d' % (i, patched))
    if proc_out.returncode != 0:
        sys.exit('FATAL: 输出编码失败')
    return i, patched, text_w, text_h, a128


# ---------- 阶段3/4：门禁 ----------
def gate(out, baseline, tmp, dur):
    print('[3] 全片 OCR 门禁（每 0.5s 一帧）')
    ok_all = True
    report = []
    t = 0.2
    while t < dur - 0.2:
        f = tmp / ('gate_%05d.jpg' % int(round(t * 10)))
        grab(out, t, f)
        res = ocr_boxes(f)
        base_found = [h for h in res if is_base(h[0], baseline)]
        new_found = [h for h in res if not is_base(h[0], baseline) and len(norm(h[0])) >= 3]
        status = 'PASS' if base_found and not new_found else 'FAIL'
        if status == 'FAIL':
            ok_all = False
        report.append((t, status, [h[0] for h in base_found], [h[0] for h in new_found]))
        print('    %.1fs %s base=%s new=%s' % (t, status, [h[0] for h in base_found], [h[0] for h in new_found]))
        t += 0.5
    return ok_all, report


def visual_gate(out, bands_px, tmp, dur):
    """艺术字回退门禁：成片每0.5s帧的白字带对贴字带包络覆盖 ≥0.35，否则失败。"""
    print('[3] 全片视觉白字带门禁（每 0.5s 一帧）')
    if not bands_px:
        print('    WARN: 无白字带框，视觉门禁不可用 -> 按不通过处理')
        return False, []
    env = (min(b[1] for b in bands_px) / H - 0.05, max(b[3] for b in bands_px) / H + 0.05)
    env = (max(0.0, env[0]), min(1.0, env[1]))
    ok_all = True
    report = []
    t = 0.2
    while t < dur - 0.2:
        f = tmp / ('vgate_%05d.jpg' % int(round(t * 10)))
        grab(out, t, f)
        bands, _meta = visual_text.detect_bands(imread(f))
        cov = visual_text.coverage(bands, env)
        status = 'PASS' if cov >= 0.35 else 'FAIL'
        if status == 'FAIL':
            ok_all = False
        report.append((t, status, cov, len(bands)))
        print('    %.1fs %s coverage=%.2f bands=%d' % (t, status, cov, len(bands)))
        t += 0.5
    return ok_all, report


def residue_check(out, tmp, a128):
    print('[4] 残迹复查')
    text_white = int((a128 * 1).sum())  # 贴字文字量参考
    dur = probe_duration(out)
    for frac in (0.60, 0.70, 0.80, 0.90, 0.96):
        t = min(dur * frac, max(0.2, dur - 0.15))
        fr = grab(out, t, tmp / 'chk.jpg')
        hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV)
        n = int(((hsv[:, :, 2] >= 140) & (hsv[:, :, 1] <= 150)).sum())
        print('    %.1fs 全画面白像素=%d (贴字文字量参考≈%d)' % (t, n, text_white))


def make_contact(out, contact_path):
    run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-i', str(out),
         '-vf', "select='not(mod(n,30))',scale=240:427,tile=3x2", '-frames:v', '1',
         '-q:v', '3', str(contact_path)], check=True)


def main():
    ap = argparse.ArgumentParser(description='镂空文字跟随运动贴字（文字全程保留，无特效）')
    ap.add_argument('--raw', required=True, help='原始成片（模型输出，文字可能被裁）')
    ap.add_argument('--cover', required=True, help='封面图（OCR 基线）')
    ap.add_argument('--text-png', required=True, help='镂空文字层 RGBA（extract_text_layer.py 产出）')
    ap.add_argument('--box', required=True, help='文字 union 框 x0,y0,x1,y1（参考坐标系）')
    ap.add_argument('--out', required=True, help='输出成片 mp4')
    ap.add_argument('--ref-t', type=float, default=None, help='参考帧时刻（默认自动探测）')
    ap.add_argument('--start-patch', type=float, default=None, help='开始贴字时刻（默认=ref_t）')
    ap.add_argument('--base-scale', type=float, default=0.85)
    ap.add_argument('--k-follow', type=float, default=0.6)
    ap.add_argument('--ema-a', type=float, default=0.30)
    ap.add_argument('--bands-file', default=None,
                    help='艺术字回退：白字带框 JSON(text_bands.json)，残迹检测限定带内')
    ap.add_argument('--no-gate', action='store_true', help='跳过OCR门禁（仅调试）')
    a = ap.parse_args()

    raw, out = Path(a.raw), Path(a.out)
    text_png = Path(a.text_png)
    box = [int(v) for v in a.box.split(',')]
    if len(box) != 4:
        sys.exit('FATAL: --box 格式应为 x0,y0,x1,y1')
    bands_px = None
    if a.bands_file:
        bf = Path(a.bands_file)
        if bf.exists():
            with open(str(bf), 'r', encoding='utf-8') as f:
                bands_px = [tuple(v) for v in json.load(f).get('bands', [])]
            print('    加载白字带框 %d 个（残迹检测限定带内）' % len(bands_px))
    tmp = out.parent / (out.stem + '_tmp')
    tmp.mkdir(exist_ok=True)

    baseline = build_baseline(a.cover)
    if not baseline:
        print('WARN: 封面基线 OCR 未检出文字（艺术字封面），门禁切换为视觉白字带模式')
    print('    baseline:', baseline)

    dur = probe_duration(raw)
    print('    raw duration: %.3f' % dur)

    ref_t = a.ref_t
    start_patch = a.start_patch
    if baseline:
        if ref_t is None or start_patch is None:
            p_ref, p_start = auto_probe(raw, baseline, dur, tmp)
            ref_t = ref_t or p_ref
            start_patch = start_patch or p_start
    else:
        # 无 OCR 基线：固定从 0.5s 开始贴字，全程保留
        ref_t = ref_t or 0.5
        start_patch = start_patch or 0.5
    print('    ref_t=%.2f start_patch=%.2f' % (ref_t, start_patch))

    sm = estimate_motion(raw, ref_t, start_patch, dur, tmp)
    n_frames, n_patched, tw, th, a128 = composite(
        raw, out, text_png, box, sm, start_patch,
        a.base_scale, a.k_follow, a.ema_a, baseline, bands_px)

    ok_all = True
    report = []
    if not a.no_gate:
        if baseline:
            ok_all, report = gate(out, baseline, tmp, dur)
        else:
            ok_all, report = visual_gate(out, bands_px, tmp, dur)
        residue_check(out, tmp, a128)

    contact = out.parent / (out.stem + '_6帧.jpg')
    make_contact(out, contact)

    state = {
        'output': str(out),
        'contact': str(contact),
        'raw': str(raw),
        'text_png': str(text_png),
        'box': box,
        'ref_t': ref_t,
        'patch_start': start_patch,
        'base_scale': a.base_scale,
        'k_follow': a.k_follow,
        'ema_a': a.ema_a,
        'frames_total': n_frames,
        'frames_patched': n_patched,
        'motion_samples': [(round(s[0], 2), round(s[1], 4), round(np.degrees(s[2]), 3),
                            round(s[3], 1), round(s[4], 1)) for s in sm],
        'gate_report': [{'t': r[0], 'status': r[1]} for r in report],
        'gate_all_pass': ok_all,
    }
    state_path = out.parent / (out.stem + '_state.json')
    with open(state_path, 'w', encoding='utf-8') as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1)

    print('=' * 50)
    print('门禁结果:', '全部通过' if ok_all else '存在失败帧（或不适用）')
    print('输出:', out)
    print('联系表:', contact)
    sys.exit(0 if ok_all else 2)


if __name__ == '__main__':
    main()
