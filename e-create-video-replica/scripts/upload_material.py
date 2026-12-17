# -*- coding: utf-8 -*-
"""易创素材分片上传：init -> part -> complete。
用法: python upload_material.py <文件路径> [jwt.txt路径]
输出: JSON {materialId, name, url}
"""
import json
import os
import sys
import urllib.request
import uuid

BASE_URL = "https://ec.adsl.cn/prod-api"


def _jwt():
    p = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'jwt.txt')
    t = open(p, encoding='utf-8').read().strip()
    if t.startswith('Bearer '):
        t = t[7:]
    return 'Bearer ' + t


def _req(method, url, headers=None, data=None):
    if headers is None:
        headers = {'Authorization': _jwt()}
    else:
        headers.setdefault('Authorization', _jwt())
    if isinstance(data, dict):
        data = json.dumps(data).encode('utf-8')
        headers.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read().decode('utf-8')
    return json.loads(body)


def upload(path):
    name = os.path.basename(path)
    size = os.path.getsize(path)
    # 1. init
    init = _req('POST', f'{BASE_URL}/material/upload/init', data={'name': name, 'size': size})
    if init.get('code') != 200:
        raise RuntimeError(f"init 失败: {init}")
    material_id = init['data']['materialId']
    print(f"[init] materialId={material_id} name={name} size={size}", flush=True)
    # 2. part（multipart）
    boundary = '----wb' + uuid.uuid4().hex
    with open(path, 'rb') as f:
        content = f.read()
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="materialId"\r\n\r\n{material_id}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="partNumber"\r\n\r\n1\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f'Content-Type: application/octet-stream\r\n\r\n'
    ).encode('utf-8')
    tail = f'\r\n--{boundary}--\r\n'.encode('utf-8')
    body = head + content + tail
    req = urllib.request.Request(
        f'{BASE_URL}/material/upload/part', data=body, method='POST',
        headers={'Authorization': _jwt(), 'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(req, timeout=300) as r:
        part = json.loads(r.read().decode('utf-8'))
    if part.get('code') != 200:
        raise RuntimeError(f"part 失败: {part}")
    print(f"[part] ok etag={part.get('data', {}).get('etag')}", flush=True)
    # 3. complete
    done = _req('POST', f'{BASE_URL}/material/upload/complete', data={'materialId': material_id})
    if done.get('code') != 200:
        raise RuntimeError(f"complete 失败: {done}")
    url = done.get('data', {}).get('url') or done.get('data', {}).get('fileUrl', '')
    print(f"[complete] ok url={url}", flush=True)
    return {'materialId': material_id, 'name': name, 'url': url}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__, flush=True)
        sys.exit(1)
    print(json.dumps(upload(sys.argv[1]), ensure_ascii=False))
