# -*- coding: utf-8 -*-
"""易创复刻：保存参考图映射 + 提交分镜 一键脚本。
用法:
  python submit_storyboard.py <task_id> <图1id,图2id,图3id> <角色名=1,角色名=2,...> [resolution=720p] [ratio=] [jwt.txt路径]
说明:
  - 从当前工作目录 task_state.json 读取任务快照中的 script（角色占位符 {角色名}）
  - 按映射把 {角色名} 替换为 @图片N；未映射角色去掉大括号保留角色名（保持原视频形象）
  - PUT references 保存映射，POST storyboard 提交分镜
"""
import json
import os
import sys
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
SPACE = os.path.dirname(BASE)
BASE_URL = "https://ec.adsl.cn/prod-api"


def _jwt():
    p = sys.argv[6] if len(sys.argv) > 6 else os.path.join(SPACE, 'jwt.txt')
    t = open(p, encoding='utf-8').read().strip()
    if t.startswith('Bearer '):
        t = t[7:]
    return 'Bearer ' + t


def _call(method, url, data=None):
    headers = {'Authorization': _jwt()}
    body = None
    if data is not None:
        body = json.dumps(data).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return {'http_error': e.code, 'body': e.read().decode('utf-8')[:2000]}


def main():
    task_id = sys.argv[1]
    img_ids = [int(x) for x in sys.argv[2].split(',')]
    mapping = {}
    for pair in sys.argv[3].split(','):
        k, v = pair.rsplit('=', 1)
        mapping[k] = int(v)
    resolution = sys.argv[4] if len(sys.argv) > 4 else '720p'
    ratio = sys.argv[5] if len(sys.argv) > 5 else ''

    snap = json.load(open(os.path.join(os.getcwd(), 'task_state.json'), encoding='utf-8'))
    script = snap['data']['videoReplica']['script']
    chars = snap['data']['videoReplica'].get('characters') or []
    mapped_names = set(mapping.keys())
    for name, idx in mapping.items():
        script = script.replace('{' + name + '}', f'@图片{idx}')
    # 未映射角色：去掉大括号保留角色名，提示模型保持原视频形象
    import re
    for m in re.finditer(r'\{([^{}]+)\}', script):
        raw = m.group(1)
        if raw in mapped_names:
            continue
        script = script.replace('{' + raw + '}', raw)
    left = script.count('{')
    print(f"脚本替换完成，残留占位符: {left}", flush=True)
    print(f"角色列表: {[c.get('name') for c in chars]}", flush=True)
    print(f"映射: {mapping}", flush=True)
    if left:
        print("警告：仍有未替换的角色占位符，请核对映射", flush=True)

    r1 = _call('PUT', f'{BASE_URL}/tool/video-replica/{task_id}/references',
               {'referenceImageIds': img_ids, 'characterRefMapping': mapping})
    print('[references]', json.dumps(r1, ensure_ascii=False)[:500], flush=True)

    r2 = _call('POST', f'{BASE_URL}/tool/video-replica/{task_id}/storyboard', {
        'task_id': int(task_id),
        'script': script,
        'resolution': resolution,
        'ratio': ratio,
        'referenceImageIds': img_ids,
        'characterRefMapping': mapping,
        'storyboardModel': '',
    })
    print('[storyboard]', json.dumps(r2, ensure_ascii=False)[:500], flush=True)


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__, flush=True)
        sys.exit(1)
    main()
