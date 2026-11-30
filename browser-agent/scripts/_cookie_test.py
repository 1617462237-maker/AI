#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线验证 browser-agent 的 cookie / 登录态复用能力。
流程：启动本地 http 服务 -> launch -> 注入 cookie -> 读取 -> 导出 ->
      用导出的 storage_state 重新 launch 验证免登录复用 -> 检查文件。
"""
import asyncio
import json
import os
import sys
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import browser_agent  # noqa: E402

BASE_DIR = HERE
COOKIES = os.path.join(BASE_DIR, "_cookies_out.json")
STATE = os.path.join(BASE_DIR, "_state_out.json")


def start_http():
    os.chdir(BASE_DIR)
    srv = HTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


async def main():
    srv, port = start_http()
    base = "http://127.0.0.1:%d/_test_page.html" % port
    print("local server:", base)

    # ---- 第一轮：登录态生成 ----
    s = browser_agent.Session()
    async with browser_agent.async_playwright() as p:
        s.pw = p
        r = await s.launch({"browser": "chromium", "headless": True})
        print("launch:", r)
        await s.goto({"url": base})
        # 注入一个“登录态”cookie
        r = await s.add_cookies({"cookies": [
            {"name": "sessionid", "value": "abc123xyz", "domain": "127.0.0.1", "path": "/", "httpOnly": True},
            {"name": "token", "value": "tk_9988", "domain": "127.0.0.1", "path": "/"},
        ]})
        print("add_cookies:", r)
        g = await s.get_cookies({})
        print("get_cookies count:", g["count"], "| names:", [c["name"] for c in g["cookies"]])
        assert g["count"] >= 2, "注入的 cookie 未读到"
        sc = await s.save_cookies({"path": COOKIES})
        print("save_cookies:", sc["path"], "count=", sc["count"])
        ss = await s.save_state({"path": STATE})
        print("save_state:", ss["path"], "cookies=", ss["cookies"])
        await s.close({})

    # ---- 第二轮：用 storage_state 免登录复用 ----
    s2 = browser_agent.Session()
    async with browser_agent.async_playwright() as p:
        s2.pw = p
        r = await s2.launch({"browser": "chromium", "headless": True, "storage_state": STATE})
        print("launch(restore):", r)
        await s2.goto({"url": base})
        g2 = await s2.get_cookies({})
        print("restored get_cookies count:", g2["count"], "| names:", [c["name"] for c in g2["cookies"]])
        assert g2["count"] >= 2, "storage_state 复用失败"
        # 用导出文件再次 add_cookies 验证文件注入路径
        r3 = await s2.add_cookies({"file": COOKIES})
        print("add_cookies(from file):", r3)
        await s2.close({})

    # 校验导出文件内容
    with open(COOKIES, "r", encoding="utf-8") as f:
        cj = json.load(f)
    print("cookies file ok, entries:", len(cj))
    with open(STATE, "r", encoding="utf-8") as f:
        sj = json.load(f)
    print("state file ok, cookies:", len(sj.get("cookies", [])), "has localStorage:",
          bool(sj.get("origins")))

    srv.shutdown()
    print("COOKIE_TEST_PASSED")


if __name__ == "__main__":
    asyncio.run(main())
