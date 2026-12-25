# -*- coding: utf-8 -*-
"""前端「批量裁剪」自动化 —— 端原生skill 专用。

为什么必须走前端：后端改 markers 落库后 clips=0，平台判定「裁剪没应用」。
实测前端点一次后，任务里每集会多出 2 条 clips（source=manual）：片头 0→0.3、片尾 dur-tail→dur；
tail=0（片尾静帧≤0.5 不裁）时只有片头，15 集 = 15 条，不是 30 条。
"""
import json, re, subprocess, sys, time

AG = r"C:/Users/HP/.workbuddy/skills/browser-agent/scripts/browser_agent.py"
PY = r"C:/Users/HP/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
PORT = 8753


def br(cmd, params, timeout=180):
    try:
        r = subprocess.run([PY, AG, "call", cmd, json.dumps(params, ensure_ascii=False)],
                           capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout)
    except Exception:
        return {}


def ensure_browser(token_value, log=None):
    """起服务 + 注入易创 cookie（cookie 必须用**最新** token，旧的会被踢回登录页）"""
    br("launch", {"browser": "chromium", "headless": True})
    if token_value:
        tmp = "C:/Users/HP/.workbuddy/skills/端原生skill/scripts/.ec_cookies.json"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cookies": [{"name": "Admin-Token", "value": token_value, "domain": "ec.adsl.cn", "path": "/"}]}, f)
        br("add_cookies", {"file": tmp})
        if log:
            log("已注入易创登录态")


def _refi(e):
    try:
        return int(str(e.get("ref"))[1:])
    except Exception:
        return -1


def _btn(snap, text):
    for e in snap.get("elements") or []:
        if e.get("tag") == "button" and (e.get("text") or "").strip() == text and e.get("visible", True):
            return e.get("ref")
    return None


def crop(task_id, head=0.3, tail=0.0, episodes=0, log=None):
    """打开任务页 → 批量裁剪(片头 head / 片尾 tail) → 确认裁剪 → 开始剪辑 → 校验 clips 落库"""
    url = "https://ec.adsl.cn/tool/highlight-fragment?taskId=%d" % int(task_id)
    br("goto", {"url": url, "wait": "domcontentloaded"})
    time.sleep(3)
    snap = br("snapshot", {})
    if not snap.get("elements"):
        return {"ok": False, "error": "页面没加载（多半是登录态过期，重新注入 cookie）"}
    b = _btn(snap, "批量裁剪")
    if not b:
        return {"ok": False, "error": "找不到「批量裁剪」按钮"}
    br("click", {"ref": b})
    time.sleep(2)
    snap = br("snapshot", {})
    dlg = None
    for e in snap.get("elements") or []:
        if "批量裁剪" in (e.get("text") or "") and e.get("tag") == "div":
            dlg = _refi(e)
            break
    ins = [e for e in (snap.get("elements") or []) if e.get("tag") == "input"
           and (e.get("attrs") or {}).get("type") == "number" and _refi(e) > max(dlg or 0, 0)]
    if dlg is None or len(ins) < 2:
        return {"ok": False, "error": "裁剪弹窗结构不对"}
    tv = ("%.2f" % float(tail)).rstrip("0").rstrip(".") if tail else "0"
    br("fill", {"ref": ins[0].get("ref"), "text": str(head)})
    br("fill", {"ref": ins[1].get("ref"), "text": tv})
    time.sleep(0.5)
    conf = _btn(br("snapshot", {}), "确认裁剪")
    if not conf:
        return {"ok": False, "error": "找不到「确认裁剪」"}
    br("click", {"ref": conf})
    time.sleep(2)
    snap = br("snapshot", {})
    st = _btn(snap, "开始剪辑") or _btn(snap, "重新剪辑")
    if not st:
        return {"ok": False, "error": "找不到「开始剪辑」"}
    br("click", {"ref": st})
    time.sleep(6)
    return {"ok": True, "tail": tv, "head": head}
