#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 mock TikTok Ads Manager UI —— 供 tiktok_browser_cleaner.py 端到端演练。

用法：python mock_tiktok_ui.py --port 18766
路径：
  /i18n/manage/campaign?aadvid=X  广告列表（2 拒审 + 1 审核中 + 1 正常 + 1 暂停）
  /i18n/manage/creative?aadvid=X  素材库（1 个可删 + 1 个被 3 个广告引用）
删除交互：勾选 → Delete 按钮 → Confirm 弹窗 → 行消失（模拟真实后台流程）。
持久化：删除结果保存在进程内存，页面 reload 后已删行不再出现（模拟服务端状态）。
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

DELETED = set()  # 已删除的素材名（进程内存，模拟服务端持久化）

ALL_VIDEOS = [
    ("violation_video.mp4", "used in 0 ads"),
    ("busy_video.mp4", "used in 3 ads"),
    ("normal_video.mp4", "used in 2 ads"),
]


def creative_html():
    rows = "".join(
        f'<tr class="vrow"><td>{n}</td><td>{u}</td>'
        f'<td><input type="checkbox" class="vcb" /></td></tr>'
        for n, u in ALL_VIDEOS if n not in DELETED
    )
    return """<!DOCTYPE html><html><head><title>Creative Library</title></head><body>
<h1>Creative Library - Videos</h1>
<input id="search" placeholder="Search videos" />
<table id="vtable">
  <tr><td>Video</td><td>Usage</td><td></td></tr>
  %s
</table>
<button id="delBtn" style="display:none">Delete</button>
<div id="confirmDlg" style="display:none">
  <p>Are you sure you want to delete the selected videos?</p>
  <button id="confirmBtn">Confirm</button>
  <button id="cancelBtn">Cancel</button>
</div>
<script>
  let checked = new Set();
  document.querySelectorAll('.vcb').forEach(cb => cb.addEventListener('change', () => {
    const row = cb.closest('tr');
    const name = row.querySelector('td').innerText.trim();
    if (cb.checked) { checked.add(name); } else { checked.delete(name); }
    document.getElementById('delBtn').style.display = checked.size ? '' : 'none';
  }));
  document.getElementById('delBtn').addEventListener('click', () => {
    document.getElementById('confirmDlg').style.display = 'block';
  });
  document.getElementById('confirmBtn').addEventListener('click', () => {
    checked.forEach(name => fetch('/api/delete', {method:'POST', body: name}));
    document.querySelectorAll('.vrow').forEach(r => {
      const name = r.querySelector('td').innerText.trim();
      if (checked.has(name)) { r.remove(); }
    });
    checked.clear();
    document.getElementById('delBtn').style.display = 'none';
    document.getElementById('confirmDlg').style.display = 'none';
  });
  document.getElementById('cancelBtn').addEventListener('click', () => {
    document.getElementById('confirmDlg').style.display = 'none';
  });
  document.getElementById('search').addEventListener('keyup', e => {
    if (e.key === 'Enter') {
      const kw = e.target.value.toLowerCase();
      document.querySelectorAll('.vrow').forEach(r => {
        r.style.display = r.innerText.toLowerCase().includes(kw) ? '' : 'none';
      });
    }
  });
</script>
</body></html>""" % rows


CAMPAIGN_HTML = """<!DOCTYPE html><html><head><title>Campaign Management</title></head><body>
<h1>Campaign Management</h1>
<input placeholder="Search campaigns" />
<table>
  <tr><td>Ad name</td><td>Status</td></tr>
  <tr><td>violation_video.mp4 ad 7711274679440490497</td><td>Disapproved</td></tr>
  <tr><td>busy_video.mp4 ad 7711274679440490498</td><td>Rejected</td></tr>
  <tr><td>reviewing_video.mp4 ad 7711274679440490499</td><td>In review</td></tr>
  <tr><td>normal_video.mp4 ad 7711274679440490500</td><td>Active</td></tr>
  <tr><td>paused_video.mp4 ad 7711274679440490501</td><td>Paused</td></tr>
</table>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if "campaign" in path:
            body = CAMPAIGN_HTML
        elif "creative" in path:
            body = creative_html()
        else:
            body = "<html><body>mock tiktok ui</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        name = self.rfile.read(length).decode("utf-8")
        DELETED.add(name)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"deleted": name}).encode("utf-8"))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18766)
    args = ap.parse_args()
    print(f"mock tiktok ui listening on http://127.0.0.1:{args.port}", flush=True)
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
