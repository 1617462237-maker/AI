#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
browser_agent.py — 跨主流浏览器的 Agent 式页面控制引擎 (Playwright)

设计目标
--------
* 一个常驻后台的 HTTP 服务 (`serve`) 持有浏览器实例，跨多次命令保持页面状态。
* 通过 `call <method> <json>` 向前端服务发送指令并取回结构化结果。
* 支持浏览器: chromium(含 Chrome/Edge 通道)、firefox、webkit(Safari 引擎)。
* 提供 "快照(snapshot)" 能力，自动为可交互元素分配稳定 ref，供 Agent 循环决策。
* 登录态复用: save_state / storage_state 整体恢复，或 get_cookies / add_cookies / save_cookies 单独管理 cookie。

用法
----
  # 1) 以后台方式启动服务 (保留浏览器进程)
  python browser_agent.py serve --port 8753 --browser chromium --headless true

  # 2) 在另一条命令中驱动任务
  python browser_agent.py call launch   '{"browser":"chromium","headless":true}'
  python browser_agent.py call goto     '{"url":"https://www.bing.com"}'
  python browser_agent.py call snapshot '{}'
  python browser_agent.py call fill     '{"ref":"e3","text":"playwright"}'
  python browser_agent.py call click    '{"ref":"e5"}'
  python browser_agent.py call screenshot '{"path":"shot.png"}'
  python browser_agent.py call close    '{}'

所有 call 的结果均为单行 JSON，便于 Agent 解析。
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import traceback
from urllib.parse import urlparse

try:
    from playwright.async_api import async_playwright, Error as PWError
except ImportError:
    sys.stderr.write(
        "ERROR: playwright 未安装。请先执行:\n"
        "  python -m venv <venv> && <venv>/Scripts/pip install playwright\n"
        "  <venv>/Scripts/playwright install chromium   # 或其它浏览器\n"
    )
    sys.exit(2)


# ---------------------------------------------------------------------------
# 前端 JS：为元素生成唯一 CSS 选择器 + 提取语义信息
# ---------------------------------------------------------------------------
ELEMENT_SCRIPT = r"""
() => {
  function cssEsc(s){ return (window.CSS && CSS.escape) ? CSS.escape(s) : s; }
  function unique(sel){
    try { return document.querySelectorAll(sel).length === 1; }
    catch(e){ return false; }
  }
  function buildPath(el){
    var parts = [];
    var node = el;
    while (node && node.nodeType === 1 && node.tagName !== 'HTML') {
      var tag = node.tagName.toLowerCase();
      var sel = tag;
      if (node.id) { sel = '#' + cssEsc(node.id); parts.unshift(sel); break; }
      if (node.getAttribute('name')) sel += '[name="' + cssEsc(node.getAttribute('name')) + '"]';
      else if (node.getAttribute('aria-label')) sel += '[aria-label="' + cssEsc(node.getAttribute('aria-label')) + '"]';
      else if (node.getAttribute('placeholder')) sel += '[placeholder="' + cssEsc(node.getAttribute('placeholder')) + '"]';
      else if (node.getAttribute('data-testid')) sel += '[data-testid="' + cssEsc(node.getAttribute('data-testid')) + '"]';
      var sibs = node.parentNode ? Array.prototype.slice.call(node.parentNode.children) : [];
      var same = sibs.filter(function(c){ return c.tagName === node.tagName; });
      if (same.length > 1) sel += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
      parts.unshift(sel);
      node = node.parentNode;
    }
    return parts.join(' > ') || 'html';
  }
  function selectorFor(el){
    if (el.id && unique('#' + cssEsc(el.id))) return '#' + cssEsc(el.id);
    var s = buildPath(el);
    if (unique(s)) return s;
    // 退回带 nth-of-type 的完整路径
    var full = [];
    var n = el;
    while (n && n.nodeType === 1 && n.tagName !== 'HTML') {
      var t = n.tagName.toLowerCase();
      var sibs = n.parentNode ? Array.prototype.slice.call(n.parentNode.children) : [];
      var same = sibs.filter(function(c){ return c.tagName === n.tagName; });
      var seg = t + (same.length > 1 ? ':nth-of-type(' + (same.indexOf(n) + 1) + ')' : '');
      full.unshift(seg);
      n = n.parentNode;
    }
    return full.join(' > ');
  }
  var SEL = 'a,button,input,select,textarea,label,[role="button"],[role="link"],'
          + '[role="menuitem"],[role="tab"],summary,details,[tabindex],img[onclick],'
          + '[contenteditable="true"]';
  var nodes = Array.prototype.slice.call(document.querySelectorAll(SEL));
  var out = [];
  for (var i = 0; i < nodes.length; i++) {
    var el = nodes[i];
    if (el.offsetParent === null && getComputedStyle(el).position !== 'fixed') {
      // 跳过不可见元素 (除 fixed 定位)
      if (el.getClientRects().length === 0) continue;
    }
    var rect = el.getBoundingClientRect();
    var txt = (el.innerText || el.textContent || el.value || el.getAttribute('aria-label') || '').replace(/\\s+/g,' ').trim().slice(0, 80);
    var attrs = {};
    ['id','name','type','placeholder','value','href','alt','role','title','aria-label','data-testid']
      .forEach(function(k){ var v = el.getAttribute(k); if (v) attrs[k] = v.slice(0,120); });
    out.push({
      tag: el.tagName.toLowerCase(),
      text: txt,
      attrs: attrs,
      selector: selectorFor(el),
      sig: (el.tagName.toLowerCase() + '|' + txt + '|' + (attrs.id||'') + '|' + (attrs.name||'') + '|' + (attrs.placeholder||'')),
      visible: rect.width > 0 && rect.height > 0
    });
  }
  return out;
}
"""


class Session:
    """持有浏览器/页面状态，并提供动作方法。"""

    def __init__(self):
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None
        self.elements = {}          # ref -> {selector, sig}
        self.browser_type = "chromium"
        # 截图统一放在系统临时目录，避免污染用户工作区/技能目录
        self.shots_dir = os.path.join(tempfile.gettempdir(), "browser_agent_shots")
        os.makedirs(self.shots_dir, exist_ok=True)

    # ---- 启动 / 关闭 -----------------------------------------------------
    async def launch(self, params):
        browser = (params.get("browser") or "chromium").lower()
        headless = params.get("headless", True)
        if isinstance(headless, str):
            headless = headless.lower() in ("1", "true", "yes")
        profile = params.get("profile")
        viewport = params.get("viewport")  # "1280,800"
        user_agent = params.get("user_agent")
        proxy = params.get("proxy")

        self.browser_type = browser
        if browser in ("chromium", "chrome", "edge"):
            engine = self.pw.chromium
            channel = "chrome" if browser == "chrome" else ("msedge" if browser == "edge" else None)
        elif browser == "firefox":
            engine = self.pw.firefox
            channel = None
        elif browser == "webkit":
            engine = self.pw.webkit
            channel = None
        else:
            raise ValueError("不支持的浏览器: %s" % browser)

        launch_kwargs = dict(headless=headless, channel=channel, args=["--no-sandbox"])
        if proxy:
            launch_kwargs["proxy"] = {"server": proxy}
        storage_state = params.get("storage_state")

        if profile:
            pkwargs = dict(user_data_dir=profile, **launch_kwargs)
            if user_agent:
                pkwargs["user_agent"] = user_agent
            if storage_state:
                pkwargs["storage_state"] = storage_state
            self.context = await engine.launch_persistent_context(**pkwargs)
            self.browser = None
        else:
            self.browser = await engine.launch(**launch_kwargs)
            ctx_kwargs = {}
            if viewport:
                try:
                    w, h = viewport.split(",")
                    ctx_kwargs["viewport"] = {"width": int(w), "height": int(h)}
                except Exception:
                    pass
            if user_agent:
                ctx_kwargs["user_agent"] = user_agent
            if storage_state:
                ctx_kwargs["storage_state"] = storage_state
            self.context = await self.browser.new_context(**ctx_kwargs)

        self.page = await self.context.new_page()
        self.page.set_default_timeout(15000)
        return {"ok": True, "browser": browser, "headless": headless,
                "channel": channel, "persistent": bool(profile)}

    async def close(self, params=None):
        try:
            if self.page:
                await self.page.close()
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
        except Exception as e:
            return {"ok": True, "warning": str(e)}
        return {"ok": True, "closed": True}

    # ---- 导航 -----------------------------------------------------------
    async def goto(self, params):
        url = params["url"]
        wait = params.get("wait", "load")
        timeout = int(params.get("timeout", 20000))
        try:
            if wait in ("selector",) and params.get("wait_selector"):
                await self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                await self.page.wait_for_selector(params["wait_selector"], timeout=timeout)
            else:
                await self.page.goto(url, wait_until=wait, timeout=timeout)
        except Exception as e:
            # 网络/加载超时不一定致命，返回警告但继续
            return {"ok": False, "warning": str(e), "url": self.page.url}
        return {"ok": True, "url": self.page.url, "title": await self.page.title()}

    # ---- 快照 -----------------------------------------------------------
    async def snapshot(self, params):
        await self._auto_wait()
        data = await self.page.evaluate(ELEMENT_SCRIPT)
        self.elements = {}
        els = []
        for i, e in enumerate(data):
            ref = "e%d" % (i + 1)
            self.elements[ref] = {"selector": e["selector"], "sig": e["sig"]}
            item = {"ref": ref, "tag": e["tag"], "text": e["text"],
                    "attrs": e["attrs"], "visible": e["visible"]}
            els.append(item)
        # 页面可读文本摘要 (前 1500 字符)
        text = await self.page.evaluate(
            "() => (document.body && document.body.innerText || '').replace(/\\s+/g,' ').trim().slice(0,1500)"
        )
        return {"ok": True, "url": self.page.url, "title": await self.page.title(),
                "element_count": len(els), "elements": els, "page_text": text}

    # ---- 元素解析 -------------------------------------------------------
    async def _resolve(self, params):
        """返回 (locator, selector)。优先 ref，其次裸 selector。"""
        ref = params.get("ref")
        if ref and ref in self.elements:
            sel = self.elements[ref]["selector"]
            return self.page.locator(sel).first, sel
        sel = params.get("selector")
        if sel:
            return self.page.locator(sel).first, sel
        raise ValueError("未提供 ref 或 selector")

    async def _auto_wait(self):
        try:
            await self.page.wait_for_load_state("networkidle", timeout=1500)
        except Exception:
            pass

    # ---- 动作 -----------------------------------------------------------
    async def click(self, params):
        loc, sel = await self._resolve(params)
        await loc.click(timeout=8000)
        return {"ok": True, "action": "click", "selector": sel}

    async def fill(self, params):
        loc, sel = await self._resolve(params)
        await loc.fill(params.get("text", ""), timeout=8000)
        return {"ok": True, "action": "fill", "selector": sel, "text": params.get("text", "")}

    async def type_text(self, params):
        loc, sel = await self._resolve(params)
        await loc.click(timeout=5000)
        await loc.press_sequentially(params.get("text", ""), delay=20)
        return {"ok": True, "action": "type", "selector": sel}

    async def select(self, params):
        loc, sel = await self._resolve(params)
        val = params.get("value")
        label = params.get("label")
        if val:
            await loc.select_option(value=val, timeout=8000)
        elif label:
            await loc.select_option(label=label, timeout=8000)
        return {"ok": True, "action": "select", "selector": sel}

    async def hover(self, params):
        loc, sel = await self._resolve(params)
        await loc.hover(timeout=8000)
        return {"ok": True, "action": "hover", "selector": sel}

    async def scroll(self, params):
        loc, sel = await self._resolve(params)
        if params.get("to") == "top":
            await self.page.evaluate("window.scrollTo(0,0)")
        elif params.get("to") == "bottom":
            await self.page.evaluate("window.scrollTo(0,document.body.scrollHeight)")
        else:
            await loc.scroll_into_view_if_needed(timeout=8000)
        return {"ok": True, "action": "scroll"}

    async def press(self, params):
        key = params.get("key", "Enter")
        await self.page.keyboard.press(key)
        return {"ok": True, "action": "press", "key": key}

    async def screenshot(self, params):
        path = params.get("path") or os.path.join(self.shots_dir, "shot.png")
        full = bool(params.get("full", False))
        await self.page.screenshot(path=path, full_page=full)
        return {"ok": True, "action": "screenshot", "path": os.path.abspath(path)}

    async def extract(self, params):
        sel = params.get("selector") or (self.elements.get(params.get("ref"), {}).get("selector"))
        if not sel:
            raise ValueError("extract 需要 selector 或 ref")
        attr = params.get("attr")
        if attr:
            val = await self.page.locator(sel).first.get_attribute(attr)
        else:
            val = await self.page.locator(sel).first.inner_text()
        return {"ok": True, "selector": sel, "value": val}

    async def eval_js(self, params):
        js = params.get("js")
        if not js:
            raise ValueError("eval 需要 js")
        result = await self.page.evaluate(js)
        return {"ok": True, "result": result}

    async def back(self, params):
        await self.page.go_back()
        return {"ok": True, "action": "back", "url": self.page.url}

    async def forward(self, params):
        await self.page.go_forward()
        return {"ok": True, "action": "forward", "url": self.page.url}

    # ---- 登录态 / Cookie 管理 -------------------------------------------
    async def get_cookies(self, params):
        url = params.get("url")
        try:
            cookies = await self.context.cookies(url) if url else await self.context.cookies()
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "count": len(cookies), "cookies": cookies}

    async def add_cookies(self, params):
        """注入 cookie：支持内联数组 或 从文件读取。
        文件可是最原始的 cookie 数组，或 Playwright storage_state 格式 {"cookies":[...]}。
        """
        cookies = params.get("cookies")
        if not cookies:
            fpath = params.get("file")
            if not fpath:
                raise ValueError("add_cookies 需要 cookies 数组 或 file 路径")
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            cookies = data.get("cookies", data) if isinstance(data, dict) else data
        if not isinstance(cookies, list):
            raise ValueError("cookies 必须是数组")
        valid_same = {"Strict", "Lax", "None"}
        clean = []
        for c in cookies:
            item = {
                "name": c.get("name"),
                "value": c.get("value"),
                "path": c.get("path", "/"),
                "secure": bool(c.get("secure", False)),
                "httpOnly": bool(c.get("httpOnly", False)),
            }
            if c.get("url"):
                item["url"] = c["url"]
            elif c.get("domain"):
                item["domain"] = c["domain"]
            else:
                item["url"] = self.page.url if self.page else "https://example.com"
            s = c.get("sameSite")
            if s in valid_same:
                item["sameSite"] = s
            if c.get("expires") is not None:
                try:
                    item["expires"] = float(c["expires"])
                except Exception:
                    pass
            clean.append({k: v for k, v in item.items() if v is not None})
        await self.context.add_cookies(clean)
        return {"ok": True, "added": len(clean)}

    async def save_cookies(self, params):
        """导出纯 cookie 数组到 JSON 文件。"""
        path = params.get("path") or os.path.join(self.shots_dir, "..", "cookies.json")
        path = os.path.abspath(path)
        cookies = await self.context.cookies()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)
        return {"ok": True, "path": path, "count": len(cookies)}

    async def save_state(self, params):
        """导出完整登录态 (cookie + localStorage) 到 storage_state JSON。
        可在下次 launch 时通过 storage_state 参数整体恢复，实现免登录复用。"""
        path = params.get("path") or os.path.join(self.shots_dir, "..", "storage_state.json")
        path = os.path.abspath(path)
        state = await self.context.storage_state(path=path)
        return {"ok": True, "path": path, "cookies": len(state.get("cookies", []))}

    # 方法路由
    ROUTES = {
        "launch": launch, "close": close, "goto": goto, "snapshot": snapshot,
        "click": click, "fill": fill, "type": type_text, "select": select,
        "hover": hover, "scroll": scroll, "press": press, "screenshot": screenshot,
        "extract": extract, "eval": eval_js, "back": back, "forward": forward,
        "get_cookies": get_cookies, "add_cookies": add_cookies,
        "save_cookies": save_cookies, "save_state": save_state,
    }


# ---------------------------------------------------------------------------
# HTTP 服务 (asyncio 原生实现，零额外依赖)
# ---------------------------------------------------------------------------
SESSION = Session()
HOST = "127.0.0.1"


async def handle_client(reader, writer):
    try:
        # 读请求行 + 头
        header = await reader.readuntil(b"\r\n\r\n")
        header_text = header.decode("utf-8", "ignore")
        lines = header_text.split("\r\n")
        method, path, _ = lines[0].split(" ", 2)
        content_length = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())
        body = b""
        if content_length:
            body = await reader.readexactly(content_length)
        resp = await dispatch(method, path, body)
    except Exception as e:
        resp = {"ok": False, "error": str(e), "trace": traceback.format_exc()}
    out = json.dumps(resp, ensure_ascii=False, default=str).encode("utf-8")
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json; charset=utf-8\r\n")
    writer.write(("Content-Length: %d\r\n\r\n" % len(out)).encode("utf-8"))
    writer.write(out)
    await writer.drain()
    writer.close()


async def dispatch(method, path, body):
    if path.startswith("/health"):
        return {"ok": True, "status": "up"}
    if path.startswith("/rpc") and method == "POST":
        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except Exception as e:
            return {"ok": False, "error": "JSON 解析失败: %s" % e}
        m = payload.get("method")
        p = payload.get("params", {}) or {}
        if not m or m not in SESSION.ROUTES:
            return {"ok": False, "error": "未知方法: %s" % m}
        try:
            result = await SESSION.ROUTES[m](SESSION, p)
            return result
        except PWError as e:
            return {"ok": False, "error": "Playwright 错误: %s" % e}
        except Exception as e:
            return {"ok": False, "error": str(e), "trace": traceback.format_exc()}
    return {"ok": False, "error": "未识别的请求: %s %s" % (method, path)}


async def serve(port, autolaunch):
    async with async_playwright() as p:
        SESSION.pw = p
        if autolaunch:
            try:
                await SESSION.launch(autolaunch)
                sys.stderr.write("[serve] 已自动启动浏览器\n")
            except Exception as e:
                sys.stderr.write("[serve] 自动启动失败: %s\n" % e)
        server = await asyncio.start_server(handle_client, HOST, port)
        sys.stderr.write("[serve] 浏览器控制服务已启动 http://%s:%d\n" % (HOST, port))
        async with server:
            await server.serve_forever()


# ---------------------------------------------------------------------------
# 客户端: call <method> <json>
# ---------------------------------------------------------------------------
async def call(port, method, params_str):
    if method == "health":
        reader, writer = await asyncio.open_connection(HOST, port)
        req = ("GET /health HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n\r\n" % (HOST, port)).encode()
        writer.write(req)
        await writer.drain()
        data = b""
        while True:
            chunk = await reader.read(4096)
            if not chunk:
                break
            data += chunk
        writer.close()
        _, _, body = data.partition(b"\r\n\r\n")
        print(body.decode("utf-8", "ignore"))
        return
    payload = {"method": method, "params": {}}
    if params_str:
        if params_str.startswith("@"):
            with open(params_str[1:], "r", encoding="utf-8") as f:
                params = json.load(f)
        else:
            params = json.loads(params_str)
        payload["params"] = params
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    reader, writer = await asyncio.open_connection(HOST, port)
    req = (
        "POST /rpc HTTP/1.1\r\nHost: %s:%d\r\nContent-Type: application/json\r\n"
        "Content-Length: %d\r\nConnection: close\r\n\r\n" % (HOST, port, len(body))
    ).encode("utf-8") + body
    writer.write(req)
    await writer.drain()
    # 读响应
    data = b""
    while True:
        chunk = await reader.read(4096)
        if not chunk:
            break
        data += chunk
    writer.close()
    # 解析 HTTP 响应取 body
    head, _, body = data.partition(b"\r\n\r\n")
    print(body.decode("utf-8", "ignore"))


def main():
    parser = argparse.ArgumentParser(description="browser_agent 浏览器控制引擎")
    sub = parser.add_subparsers(dest="cmd", required=True)

    srv = sub.add_parser("serve", help="启动常驻浏览器控制服务")
    srv.add_argument("--port", type=int, default=8753)
    srv.add_argument("--browser", default="chromium")
    srv.add_argument("--headless", default="true")
    srv.add_argument("--profile", default=None)
    srv.add_argument("--viewport", default=None)
    srv.add_argument("--proxy", default=None)

    cl = sub.add_parser("call", help="向服务发送指令")
    cl.add_argument("method")
    cl.add_argument("params", nargs="?", default="")
    cl.add_argument("--port", type=int, default=8753)

    args = parser.parse_args()
    if args.cmd == "serve":
        autolaunch = {
            "browser": args.browser,
            "headless": args.headless.lower() in ("1", "true", "yes"),
            "profile": args.profile,
            "viewport": args.viewport,
            "proxy": args.proxy,
        }
        # 若指定 --profile 或显式 headless=false 才自动启动；否则仅起服务等待 launch 指令
        auto = autolaunch if (args.profile or not autolaunch["headless"]) else None
        try:
            asyncio.run(serve(args.port, auto))
        except KeyboardInterrupt:
            pass
    elif args.cmd == "call":
        asyncio.run(call(args.port, args.method, args.params))


if __name__ == "__main__":
    main()
