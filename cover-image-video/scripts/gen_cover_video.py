# -*- coding: utf-8 -*-
"""封面图片 -> 图生视频（nxxt 自备 key，不消耗积分）。

用法:
    python gen_cover_video.py --cover 封面.jpg --outdir <工作目录> [选项]

流程:
    1. 从 C:/Users/HP/.workbuddy/models.json 读取 nxxt.adsl.cn 凭据（仅进程内使用，写盘 JSON 全部脱敏）
    2. OCR 建立封面文字基线（封面自带文字必须全程保留）
    3. POST /v1/video/generations 提交图生视频任务（幂等：目录下已有 state.json 则续跑不重发）
    4. 轮询 GET /v1/video/generations/{task_id} 直到成功/失败/15分钟限额
    5. 下载原片 -> 技术 QC（720x1280、时长、解码完整性）-> OCR 门禁（每0.5s基线文字存在+零新增字幕）
    6. 产出 *_raw.mp4 原片 + state.json + 6帧联系表

注意: 模型（尤其 wan3.0-video）常无视"文字保留"提示词，在视频中后段把封面文字
扭曲/裁掉。本脚本只负责出片；文字恢复由 patch_text_follow.py 的镂空文字跟随贴字完成。
"""
import argparse
import base64
import difflib
import hashlib
import json
import re
import string
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import visual_text  # noqa: F401  (同目录共享模块：艺术字封面视觉白字带检测)

BASE = 'https://nxxt.adsl.cn/v1'
MODELS_FILE = Path('C:/Users/HP/.workbuddy/models.json')

PROMPT_KEEP_TEXT = ('以这张竖版封面图为唯一首帧，生成9:16竖屏动态视频。'
                    '保持原图人物身份、服装、整体构图与画面风格不变，不新增人物，不删减原有元素。'
                    '画面构图与四边边界完全固定不动：全片禁止任何推拉变焦、平移、旋转或镜头移动，'
                    '画面上每个元素的位置始终与原图一致。'
                    '封面图上原有的文字（剧名与副标题）是画面的固定组成部分：从第一帧到最后一帧，'
                    '文字必须始终完整、清晰、不变形地显示在画面内，绝不移动、绝不消失、绝不改写。'
                    '动态效果仅来自：光影在人物与背景上缓慢流动变化、人物发丝与衣物轻微飘动、'
                    '前景背景的光斑与景深虚化轻微呼吸变化。'
                    '全片绝对禁止新增任何文字：无字幕、无对白字幕、无标题、无水印、无logo、无字母、无数字、无对话框、无签名。')

SECRET = None
_OCR_ENGINE = None


# ---------- 工具 ----------
def get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        import cv2
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_image(path):
    result, _ = get_ocr_engine()(str(path))
    return [(str(txt).strip(), float(conf)) for _box, txt, conf in result] if result else []


def norm(text):
    keep = [c for c in text.lower() if c not in string.whitespace + string.punctuation]
    return ''.join(keep)


def similar(a, b):
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def clean(value):
    text = json.dumps(value, ensure_ascii=False)
    if SECRET:
        text = text.replace(SECRET, '[REDACTED]')
    return json.loads(text)


def write_json(path, value, exclusive=False):
    with path.open('x' if exclusive else 'w', encoding='utf-8') as f:
        json.dump(clean(value), f, ensure_ascii=False, indent=2)


def find_task(value):
    if isinstance(value, dict):
        for field in ('id', 'task_id'):
            candidate = value.get(field)
            if isinstance(candidate, str) and re.fullmatch(r'task_[A-Za-z0-9_-]+', candidate):
                return candidate
        for field in ('data', 'output'):
            if isinstance(value.get(field), dict):
                found = find_task(value[field])
                if found:
                    return found
    return None


def find_urls(value):
    found = []
    if isinstance(value, dict):
        for field, child in value.items():
            if field in ('video_url', 'result_url', 'url') and isinstance(child, str) and child.startswith('https://'):
                found.append(child)
            elif isinstance(child, (dict, list)):
                found.extend(find_urls(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(find_urls(child))
    return found


def load_key(model=None):
    config = json.loads(MODELS_FILE.read_text(encoding='utf-8-sig'))
    queue, keys, by_model = [config], set(), {}
    while queue:
        value = queue.pop()
        if isinstance(value, dict):
            if urlparse(str(value.get('url', ''))).hostname == 'nxxt.adsl.cn' and value.get('apiKey'):
                keys.add(value['apiKey'])
                by_model.setdefault(str(value.get('id', '')), value['apiKey'])
            queue.extend(v for v in value.values() if isinstance(v, (dict, list)))
        elif isinstance(value, list):
            queue.extend(value)
    if not keys:
        raise ValueError('nxxt 配置缺失；停止，不猜测')
    if len(keys) > 1:
        # 多账户凭据并存时, 精确取当前所用模型条目绑定的 key, 不瞎猜
        if model and by_model.get(model) in keys:
            return by_model[model]
        raise ValueError('nxxt 凭据不唯一且无法按模型定位；停止，不猜测')
    return keys.pop()


# ---------- QC 门禁 ----------
def ocr_gate(video, baseline, duration, outdir):
    missing, added, detail = [], [], []
    t, idx = 0.2, 0
    while t < duration - 0.15:
        idx += 1
        frame = outdir / ('ocr_frame_%02d.jpg' % idx)
        subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', '%.2f' % t,
                        '-i', str(video), '-frames:v', '1', '-q:v', '3', str(frame)],
                       capture_output=True, text=True, timeout=90, check=True)
        texts = [(txt, conf) for txt, conf in ocr_image(frame) if conf >= 0.45]
        matched = [txt for txt, _c in texts if any(similar(txt, b) >= 0.5 for b in baseline)]
        unmatched = [txt for txt, _c in texts if not any(similar(txt, b) >= 0.5 for b in baseline)]
        detail.append('%.2fs matched=%d added=%d hits=%s' % (t, len(matched), len(unmatched), texts))
        if not matched:
            missing.append('%.2f' % t)
        for txt in unmatched:
            added.append('%.2fs %r' % (t, txt))
        t += 0.5
    return missing, added, detail


def visual_gate(video, visual, duration, outdir):
    """视觉门禁（OCR 检不出艺术字时）：每0.5s帧检测白字带，
    基线包络覆盖不足=文字丢失(硬失败)；包络外出现大块白字带=疑似新增字幕(记录待复核)。"""
    import numpy as np
    env = visual['envelope']
    missing, added, detail = [], [], []
    t, idx = 0.2, 0
    while t < duration - 0.15:
        idx += 1
        frame = outdir / ('vframe_%02d.jpg' % idx)
        subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', '%.2f' % t,
                        '-i', str(video), '-frames:v', '1', '-q:v', '3', str(frame)],
                       capture_output=True, text=True, timeout=90, check=True)
        img = visual_text.imread(frame)
        bands, _meta = visual_text.detect_bands(img)
        cov = visual_text.coverage(bands, env)
        flags = visual_text.outside_bands(bands, env, margin=0.08)
        detail.append('%.2fs coverage=%.2f bands=%d' % (t, cov, len(bands)))
        if cov < 0.40:
            missing.append('%.2f' % t)
        for b in flags:
            added.append('%.2fs band y=%.2f..%.2f x=%.2f..%.2f' %
                         (t, b['y0'], b['y1'], b['x0'], b['x1']))
        t += 0.5
    return missing, added, detail


def qc(video, baseline, baseline_mode, visual, outdir, want_dur):
    probe_run = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video)],
        capture_output=True, text=True, timeout=90, check=True)
    probe = json.loads(probe_run.stdout)
    write_json(outdir / 'ffprobe.json', probe)
    videos = [v for v in probe.get('streams', []) if v.get('codec_type') == 'video']
    audio = [v for v in probe.get('streams', []) if v.get('codec_type') == 'audio']
    if len(videos) != 1:
        raise ValueError('技术检查失败：必须只有一路视频流')
    stream = videos[0]
    duration = float(probe['format']['duration'])
    # wan3.0-video 已知行为：请求 6s 约一半概率返回 5s（用户规格本就是 5-6 秒短视频），
    # 故时长容差取 [请求-1.0, 请求+0.5]，分辨率仍严格 720x1280。
    if (stream['width'], stream['height']) != (720, 1280) or not want_dur - 1.0 <= duration <= want_dur + 0.5:
        raise ValueError('技术检查失败：分辨率或时长不符 720x1280 / 时长应在[%.1f, %.1f]秒(实际%.2f)' % (
            want_dur - 1.0, want_dur + 0.5, duration))
    decode = subprocess.run(
        ['ffmpeg', '-hide_banner', '-v', 'error', '-xerror', '-i', str(video),
         '-map', '0:v:0', '-f', 'null', '-'],
        capture_output=True, text=True, timeout=180)
    if decode.returncode or decode.stderr.strip():
        raise ValueError('技术检查失败：完整解码异常')
    if baseline_mode == 'visual':
        missing, added, detail = visual_gate(video, visual, duration, outdir)
        if missing:
            raise ValueError('文字存在性门禁(视觉)失败：以下帧白字带覆盖不足 %s；帧明细=%s' % (missing, detail))
        # 包络外白字带仅记录待视觉复核，不硬失败（艺术字场景 OCR 无法确认是否文字）
    else:
        missing, added, detail = ocr_gate(video, baseline, duration, outdir)
        if missing:
            raise ValueError('文字存在性门禁失败：以下帧未检出封面文字 %s；帧明细=%s' % (missing, detail))
        if added:
            raise ValueError('新增字幕门禁失败：画面出现基线外文字 %s；帧明细=%s' % (added, detail))
    numerator, denominator = stream['avg_frame_rate'].split('/')
    fps = float(numerator) / float(denominator)
    seconds = [0, 1, 2, 3, 4, min(want_dur - 0.1, duration - 0.1)]
    frames = [round(t * fps) for t in seconds]
    selection = '+'.join('eq(n\\,%d)' % n for n in frames)
    contact = outdir / 'contact_6frames.jpg'
    subprocess.run(
        ['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-i', str(video),
         '-vf', 'select=' + selection + ',scale=240:-2,tile=3x2', '-frames:v', '1', '-q:v', '2', str(contact)],
        capture_output=True, text=True, timeout=120, check=True)
    return duration, fps, contact, len(audio), detail, added


# ---------- 主流程 ----------
def main():
    global SECRET
    ap = argparse.ArgumentParser(description='封面图片图生视频（nxxt 自备key，OCR门禁）')
    ap.add_argument('--cover', required=True, help='封面图路径（自带文字，文字为基线）')
    ap.add_argument('--outdir', required=True, help='输出工作目录（保存 state.json/原片/门禁产物）')
    ap.add_argument('--model', default='wan3.0-video')
    ap.add_argument('--duration', type=float, default=6)
    ap.add_argument('--resolution', default='720p')
    ap.add_argument('--ratio', default='9:16')
    ap.add_argument('--prompt', default=None, help='自定义提示词，缺省用"文字全程保留+禁止新增字幕"模板')
    ap.add_argument('--seed', type=int, default=None, help='随机种子(重试换seed用, 透传 seedance seed 字段)')
    ap.add_argument('--no-qc', action='store_true', help='跳过 OCR 门禁（仅调试用，正式交付禁止）')
    ap.add_argument('--timeout', type=int, default=900, help='本地轮询限额秒数（默认900=15分钟）')
    a = ap.parse_args()

    try:
        import cv2  # noqa: F401  (延迟加载，OCR 引擎内部使用)
        import numpy as np  # noqa: F401
    except ImportError:
        print('缺少 opencv-python / numpy，请先安装', file=sys.stderr)
        sys.exit(1)

    SECRET = load_key(a.model)
    cover = Path(a.cover)
    if not cover.is_file():
        raise SystemExit('原封面不存在: ' + str(cover))
    outdir = Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    raw = cover.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()

    record = dict(reference=str(cover), reference_sha256=sha,
                  model=a.model, endpoint=BASE + '/video/generations',
                  platform_credit_route=False, want_duration=a.duration,
                  visual_review_status='待视觉审核', allow_delivery=False,
                  subtitle_ban=True,
                  subtitle_ban_note='封面文字全程保留(每0.5s帧存在性检查)+负向提示禁新字幕+OCR基线对比门禁')

    baseline = [txt for txt, conf in ocr_image(cover) if conf >= 0.4]
    baseline_mode = 'ocr'
    visual = None
    if not baseline:
        # 艺术字封面 OCR 检不出文字：回退到视觉白字带基线（门禁传感器切换，门禁本身保留）
        visual = visual_text.baseline_from_image(str(cover))
        if not visual:
            raise ValueError('封面基线 OCR 未检出任何文字，且白字带视觉检测也为空，异常；停止')
        baseline_mode = 'visual'
        print('OCR 未检出文字（艺术字封面），已建立视觉白字带基线: %d 个带, 包络 y=%.2f..%.2f'
              % (len(visual['bands']), visual['envelope'][0], visual['envelope'][1]), flush=True)
    record['baseline_texts'] = baseline
    record['baseline_mode'] = baseline_mode
    record['baseline_visual'] = visual
    headers = {'Authorization': 'Bearer ' + SECRET}

    if (outdir / 'state.json').exists():
        record = json.loads((outdir / 'state.json').read_text(encoding='utf-8'))
        if record.get('reference_sha256') != sha:
            raise ValueError('原封面SHA与已有任务不符，停止')
        if record.get('status') == 'qc_pass':
            print('已通过，跳过')
            return
        baseline = record.get('baseline_texts') or baseline
        baseline_mode = record.get('baseline_mode') or baseline_mode
        visual = record.get('baseline_visual') or visual

    prompt = a.prompt or PROMPT_KEEP_TEXT
    deadline = time.monotonic() + a.timeout
    if not record.get('task_id'):
        payload = dict(model=a.model, prompt=prompt,
                       input=dict(media=[dict(type='first_frame',
                                              url='data:image/jpeg;base64,' + base64.b64encode(raw).decode())]),
                       duration=a.duration, resolution=a.resolution, ratio=a.ratio, generate_audio=False)
        if a.seed is not None:
            payload['seed'] = int(a.seed)
        write_json(outdir / 'request.json', payload, exclusive=True)
        record['status'] = 'submitting'
        record['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        write_json(outdir / 'state.json', record)
        response = requests.post(BASE + '/video/generations', headers=headers, json=payload,
                                 timeout=(20, 90), allow_redirects=False)
        try:
            data = response.json()
        except ValueError:
            data = {'raw_response': response.text[:16000]}
        write_json(outdir / 'submission_response.json',
                   dict(http_status=response.status_code, body=data), exclusive=True)
        if response.status_code not in (200, 201, 202):
            raise ValueError('提交HTTP %s：%s' % (response.status_code, json.dumps(clean(data), ensure_ascii=False)[:1500]))
        task = find_task(data)
        if not task:
            raise ValueError('响应未识别到任务号，禁止重新提交')
        record['task_id'] = task
        record['status'] = 'accepted_polling'
        record['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        write_json(outdir / 'state.json', record)
        print('submitted', task, flush=True)

    task = record['task_id']
    if not re.fullmatch(r'task_[A-Za-z0-9_-]+', task):
        raise ValueError('任务号格式不符')
    poll_index = len(list(outdir.glob('poll_[0-9][0-9][0-9][0-9].json')))
    while time.monotonic() < deadline:
        poll_index += 1
        response = requests.get(BASE + '/video/generations/' + task, headers=headers,
                                timeout=(20, 45), allow_redirects=False)
        try:
            data = response.json()
        except ValueError:
            data = {'raw_response': response.text[:16000]}
        write_json(outdir / ('poll_%04d.json' % poll_index),
                   dict(http_status=response.status_code, body=data), exclusive=True)
        if response.status_code != 200:
            raise ValueError('查询HTTP %s' % response.status_code)
        nested = data.get('data') if isinstance(data.get('data'), dict) else {}
        output = data.get('output') if isinstance(data.get('output'), dict) else {}
        status = str(data.get('status') or nested.get('status')
                     or output.get('task_status') or '').lower()
        if status in ('failed', 'failure', 'cancelled', 'canceled', 'expired'):
            raise ValueError('远程任务失败：' + json.dumps(clean(data), ensure_ascii=False)[:1800])
        if status in ('succeeded', 'success', 'completed'):
            urls = find_urls(data)
            if not urls:
                raise ValueError('成功响应未包含可识别视频地址；禁止重发')
            video = outdir / (task + '_raw.mp4')
            if not video.exists():
                download = requests.get(urls[0], timeout=(25, 180))
                download.raise_for_status()
                if download.content[:1] in (b'{', b'<'):
                    raise ValueError('下载响应不是视频')
                with video.open('xb') as f:
                    f.write(download.content)
            record['status'] = 'downloaded'
            record['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
            write_json(outdir / 'state.json', record)
            if a.no_qc:
                record.update(status='downloaded_no_qc')
                write_json(outdir / 'state.json', record)
                print('DONE(no-qc)', video, flush=True)
                return
            duration, fps, contact, audio_count, ocr_detail, added_flags = qc(
                video, baseline, baseline_mode, visual, outdir, a.duration)
            record.update(status='qc_pass', raw_video=str(video), duration=duration,
                          width=720, height=1280, fps=fps, contact_sheet=str(contact),
                          audio_streams=audio_count,
                          ocr_gate=('text_kept_all_frames_and_no_added_text' if baseline_mode == 'ocr'
                                    else 'visual_white_bands_kept_all_frames'),
                          ocr_frame_detail=ocr_detail,
                          added_text_flags=added_flags,
                          audio_note='部分模型(如wan3.0)自带环境音且无法关闭；正式交付需按项目规则静音处理',
                          updated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
            write_json(outdir / 'state.json', record)
            print('DONE', video, 'dur=%.2f' % duration, 'fps=%.2f' % fps, 'audio=%d' % audio_count, flush=True)
            for row in ocr_detail:
                print('  ', row)
            return
        record['status'] = 'accepted_polling'
        record['remote_status'] = status
        record['last_poll_index'] = poll_index
        record['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
        write_json(outdir / 'state.json', record)
        print('poll', poll_index, status, flush=True)
        time.sleep(15)
    record.update(status='timeout_tracked_no_resubmit',
                  error='达到本地轮询限额，保留远程任务号，仅可续查（重跑本脚本会自动续）',
                  updated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
    write_json(outdir / 'state.json', record)
    print('TIMEOUT 保留任务号 %s' % task, flush=True)


if __name__ == '__main__':
    main()
