#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TikTok Marketing API v1.3 本地模拟服务器（演练/测试用）

用途：没有真实 Access Token 时，验证 tiktok_cleaner.py 的完整链路
（scan → clean --dry-run → clean），并审计"是否只对违规素材发删除请求"。

模拟账号数据（advertiser_id 任意值均可，与 --advertiser-id 保持一致即可）：
  广告 101 REJECT（拒审）                    -> 视频 V101   应当删除
  广告 102 REJECT（拒审）                    -> 视频 V102   应当删除，但平台返回"被引用"→跳过
  广告 103 AUDIT + create 48h 前（审核超时） -> 视频 V103   应当删除
  广告 104 AUDIT + create 2h 前（审核中）    -> 视频 V104   不得触碰
  广告 105 ENABLE（正常投放）                -> 视频 V105   不得触碰
  广告 106 ENABLE（正常投放）                -> 视频 V102   正常广告也引用 V102（制造"被引用"场景）
  广告 107 DISABLE（暂停）                   -> 视频 V107   不得触碰

运行：python mock_tiktok_api.py [--port 18765] [--log-file PATH]
所有收到的删除请求会被记录到 log-file（JSON），用于事后审计。
"""

import argparse
import json
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ADVERTISER_ID = "7711274679440490497"  # 模拟账号（与用户真实 advertiser_id 一致）

DELETE_LOG = []
LOG_LOCK = threading.Lock()
LOG_FILE = None


def now_str(**kw):
    return (datetime.now() + timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")


def build_ads():
    return [
        {"ad_id": "101", "ad_name": "拒审广告A", "adgroup_id": "G1", "campaign_id": "C1",
         "operation_status": "REJECT", "primary_status": "STATUS_REJECT",
         "secondary_status": "REJECT", "create_time": now_str(days=-5), "status": "REJECT"},
        {"ad_id": "102", "ad_name": "拒审广告B", "adgroup_id": "G2", "campaign_id": "C1",
         "operation_status": "REJECT", "primary_status": "STATUS_REJECT",
         "secondary_status": "REJECT", "create_time": now_str(days=-3), "status": "REJECT"},
        {"ad_id": "103", "ad_name": "审核超时广告", "adgroup_id": "G3", "campaign_id": "C2",
         "operation_status": "AUDIT", "primary_status": "STATUS_AUDIT",
         "secondary_status": "AUDIT", "create_time": now_str(hours=-48), "status": "AUDIT"},
        {"ad_id": "104", "ad_name": "审核中广告(未超时)", "adgroup_id": "G4", "campaign_id": "C2",
         "operation_status": "AUDIT", "primary_status": "STATUS_AUDIT",
         "secondary_status": "AUDIT", "create_time": now_str(hours=-2), "status": "AUDIT"},
        {"ad_id": "105", "ad_name": "正常投放广告", "adgroup_id": "G5", "campaign_id": "C3",
         "operation_status": "ENABLE", "primary_status": "STATUS_ENABLE",
         "secondary_status": "DELIVERY_OK", "create_time": now_str(days=-6), "status": "ENABLE"},
        {"ad_id": "106", "ad_name": "正常广告(也引用V102)", "adgroup_id": "G6", "campaign_id": "C3",
         "operation_status": "ENABLE", "primary_status": "STATUS_ENABLE",
         "secondary_status": "DELIVERY_OK", "create_time": now_str(days=-6), "status": "ENABLE"},
        {"ad_id": "107", "ad_name": "暂停广告", "adgroup_id": "G7", "campaign_id": "C4",
         "operation_status": "DISABLE", "primary_status": "STATUS_DISABLE",
         "secondary_status": "PAUSED", "create_time": now_str(days=-7), "status": "DISABLE"},
    ]


CREATIVES = [
    {"creative_id": "CR101", "ad_id": "101", "video_id": "V101"},
    {"creative_id": "CR102", "ad_id": "102", "video_id": "V102"},
    {"creative_id": "CR103", "ad_id": "103", "video_id": "V103"},
    {"creative_id": "CR104", "ad_id": "104", "video_id": "V104"},
    {"creative_id": "CR105", "ad_id": "105", "video_id": "V105"},
    {"creative_id": "CR106", "ad_id": "106", "video_id": "V102"},  # 正常广告也引用 V102
    {"creative_id": "CR107", "ad_id": "107", "video_id": "V107"},
]

VIDEO_NAMES = {
    "V101": "违规视频-拒审A.mp4", "V102": "违规视频-拒审B(被正常广告引用).mp4",
    "V103": "审核超时视频.mp4", "V104": "审核中视频.mp4",
    "V105": "正常投放视频.mp4", "V107": "暂停广告视频.mp4",
}

IN_USE_VIDEOS = {"V102"}  # 删除时平台返回"被引用"错误


def ok(data=None, message="OK"):
    return {"code": 0, "message": message, "request_id": "mock-req-1", "data": data or {}}


def err(code, message):
    return {"code": code, "message": message, "request_id": "mock-req-1", "data": {}}


def record(method, video_ids, ok_result):
    with LOG_LOCK:
        entry = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 "method": method, "video_ids": list(video_ids),
                 "result": ok_result}
        DELETE_LOG.append(entry)
        if LOG_FILE:
            Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                json.dump(DELETE_LOG, f, ensure_ascii=False, indent=2)
        print(f"[mock] DELETE 收到: method={method} video_ids={video_ids} -> {ok_result}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(parsed.query)
        path = parsed.path.rstrip("/")
        token = (q.get("access_token") or [""])[0]
        if not token:
            self._send(err(40102, "access_token is required"))
            return

        if path.endswith("/ad/get"):
            page = int((q.get("page") or ["1"])[0])
            page_size = int((q.get("page_size") or ["100"])[0])
            ads = build_ads()
            start = (page - 1) * page_size
            batch = ads[start:start + page_size]
            self._send(ok({"list": batch, "page_info": {"page": page, "page_size": page_size,
                                                        "total_number": len(ads),
                                                        "total_page": max(1, -(-len(ads) // page_size))}}))
        elif path.endswith("/creative/get"):
            filtering = q.get("filtering")
            ad_ids_filter = None
            if filtering:
                try:
                    f = json.loads(filtering[0])
                    ad_ids_filter = {str(x) for x in (f.get("ad_ids") or [])}
                except Exception:
                    pass
            creatives = [c for c in CREATIVES
                         if ad_ids_filter is None or str(c["ad_id"]) in ad_ids_filter]
            self._send(ok({"list": creatives, "page_info": {"page": 1, "page_size": 100,
                                                            "total_number": len(creatives),
                                                            "total_page": 1}}))
        elif path.endswith("/file/video/ad/info"):
            ids = q.get("video_ids")
            wanted = set()
            if ids:
                try:
                    wanted = {str(x) for x in json.loads(ids[0])}
                except Exception:
                    pass
            videos = [{"video_id": v, "name": VIDEO_NAMES.get(v, v)}
                      for v in VIDEO_NAMES if not wanted or v in wanted]
            self._send(ok({"list": videos}))
        else:
            self._send(err(40002, f"unknown mock endpoint: {path}"))

    def _do_delete(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            body = {}
        video_ids = [str(v) for v in (body.get("video_ids") or [])]
        in_use = [v for v in video_ids if v in IN_USE_VIDEOS]
        deletable = [v for v in video_ids if v not in IN_USE_VIDEOS]
        if in_use:
            # 平台行为：只要批里有被引用的视频就整批报错（保守模拟）
            record(self.command, video_ids, "REJECTED_IN_USE")
            self._send(err(60600, f"video in use: {','.join(in_use)}"))
        else:
            record(self.command, video_ids, "SUCCESS")
            self._send(ok({}, "videos deleted"))

    def do_DELETE(self):
        self._do_delete()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.rstrip("/").endswith("/file/video/ad/delete"):
            self._do_delete()
        else:
            self._send(err(40002, f"unknown mock endpoint: {parsed.path}"))

    def log_message(self, fmt, *args):
        pass  # 抑制默认访问日志


def main():
    parser = argparse.ArgumentParser(description="TikTok Marketing API 本地模拟服务器")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--log-file", default=None, help="删除请求审计日志 JSON 路径")
    args = parser.parse_args()
    global LOG_FILE
    LOG_FILE = args.log_file

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[mock] TikTok 模拟 API 已启动: http://127.0.0.1:{args.port}/open_api/v1.3", flush=True)
    print(f"[mock] advertiser_id={ADVERTISER_ID}，7 条广告 / 7 条创意（含被引用场景）", flush=True)
    if LOG_FILE:
        print(f"[mock] 删除审计日志: {LOG_FILE}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
