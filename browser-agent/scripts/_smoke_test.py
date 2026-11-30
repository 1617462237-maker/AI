#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""浏览器控制引擎离线冒烟测试：验证 launch/goto/snapshot/fill/click/extract/screenshot/close
以及 HTTP serve + call 路径。无需联网（使用本地 _test_page.html）。"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import browser_agent as ba

HERE = os.path.dirname(__file__)
PAGE = "file:///" + os.path.join(HERE, "_test_page.html").replace("\\", "/")
PORT = 8754


async def direct_test():
    print("\n=== [1] 直接引擎测试 (in-process) ===")
    async with ba.async_playwright() as p:
        s = ba.Session()
        s.pw = p
        print("launch ->", await s.launch({"browser": "chromium", "headless": True}))
        print("goto   ->", await s.goto({"url": PAGE}))
        snap = await s.snapshot({})
        print("snapshot -> element_count =", snap["element_count"], "| title =", snap["title"])
        assert snap["element_count"] >= 5, "可交互元素过少"
        inp = next(e for e in snap["elements"] if e["tag"] == "input")
        sel = next(e for e in snap["elements"] if e["tag"] == "select")
        btn = next(e for e in snap["elements"] if e["text"] and "提交" in e["text"])
        print("fill(input) ->", await s.fill({"ref": inp["ref"], "text": "playwright"}))
        print("select      ->", await s.select({"ref": sel["ref"], "value": "sh"}))
        print("click(btn)  ->", await s.click({"ref": btn["ref"]}))
        res = await s.extract({"selector": "#result"})
        print("extract #result ->", res)
        assert "playwright" in (res.get("value") or ""), "点击提交后结果未更新"
        assert "/ sh" in (res.get("value") or ""), "下拉选择未生效"
        print("screenshot ->", await s.screenshot({"path": os.path.join(HERE, "_smoke_shot.png")}))
        print("close  ->", await s.close())
    print("[1] 直接引擎测试通过 ✅")


async def http_test():
    print("\n=== [2] HTTP serve + call 路径测试 ===")
    server_task = asyncio.create_task(ba.serve(PORT, None))
    # 等待服务可读
    ready = False
    for _ in range(30):
        try:
            await ba.call(PORT, "health", "")
            ready = True
            break
        except Exception:
            await asyncio.sleep(0.2)
    assert ready, "serve 未能在预期时间内就绪"
    print("health 就绪 ✅")
    await ba.call(PORT, "launch", '{"browser":"chromium","headless":true}')
    await ba.call(PORT, "goto", '{"url":"%s"}' % PAGE)
    await ba.call(PORT, "snapshot", "{}")
    # 用稳定 selector 兜底（不依赖 ref 排序），验证 selector 路径
    await ba.call(PORT, "fill", '{"selector":"#q","text":"agent"}')
    await ba.call(PORT, "select", '{"selector":"#city","value":"gz"}')
    await ba.call(PORT, "click", '{"selector":"#go"}')
    await ba.call(PORT, "extract", '{"selector":"#result"}')
    await ba.call(PORT, "screenshot", '{"path":"_smoke_http_shot.png"}')
    await ba.call(PORT, "close", "{}")
    server_task.cancel()
    try:
        await server_task
    except asyncio.CancelledError:
        pass
    print("[2] HTTP 路径测试完成 ✅")


async def main():
    await direct_test()
    await http_test()
    print("\n全部冒烟测试通过 ✅")


if __name__ == "__main__":
    asyncio.run(main())
