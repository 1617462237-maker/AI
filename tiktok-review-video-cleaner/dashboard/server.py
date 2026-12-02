# -*- coding: utf-8 -*-
"""TikTok 卡审视频清理 - 小白网页控制台后端（纯标准库，无需安装任何依赖）。

双击 start_dashboard.bat 启动，自动打开浏览器 http://127.0.0.1:18788
页面数据全部来自 ~/.workbuddy/tiktok-cleaner/ 下的 JSON 文件，
文件一改，页面刷新即同步（页面每 5 秒自动刷新状态）。

安全铁律（与脚本一致）：
  - 默认只扫描，绝不删除；
  - 删除必须页面输入「删除」二字确认 + 后端校验；
  - 只删违规视频素材，不碰广告 / 广告组 / 广告系列。
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- 路径
HERE = Path(__file__).resolve().parent              # dashboard/
SKILL = HERE.parent                                # skill 根目录
SCRIPTS = SKILL / "scripts"
HOME = Path(os.environ.get("USERPROFILE") or Path.home())
DATA = HOME / ".workbuddy" / "tiktok-cleaner"      # 数据目录（accounts/config/reports/state）
ACCOUNTS_FILE = DATA / "accounts.json"
CONFIG_FILE = DATA / "config.json"
REPORTS_DIR = DATA / "reports"
STATE_DIR = DATA / "state"
SCREENSHOTS_DIR = DATA / "screenshots"
LOG_FILE = DATA / "dashboard_log.json"
INBOX_FILE = DATA / "inbox.json"          # 网页留言板：用户在网页上的留言写这里，AI 助手对话时读取即可同步
MOCK_PORT = 18766
PORT = 18788

# ---------------------------------------------------------------- Python 环境（带 playwright 的解释器）
def find_python():
    """找一个装了 playwright 的 python；找不到就退回系统 python（此时只能演示 mock 之外的部分）。"""
    cands = [
        HOME / ".workbuddy" / "binaries" / "python" / "envs" / "default" / "Scripts" / "python.exe",
        HOME / ".workbuddy" / "binaries" / "python" / "versions" / "3.13.12" / "python.exe",
    ]
    for c in cands:
        if c.exists():
            try:
                r = subprocess.run([str(c), "-c", "import playwright"],
                                   capture_output=True, timeout=30)
                if r.returncode == 0:
                    return str(c)
            except Exception:
                pass
    return sys.executable or "python"

PY = find_python()
try:
    _r = subprocess.run([PY, "-c", "import playwright"], capture_output=True, timeout=30)
    PLAYWRIGHT_OK = _r.returncode == 0
except Exception:
    PLAYWRIGHT_OK = False

# ---------------------------------------------------------------- 小工具
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default

def save_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def log(msg, task_id=None):
    line = f"[{now_str()}] {msg}"
    print(line, flush=True)
    with LOG_LOCK:
        LOGS.append(line)
        LOGS[:] = LOGS[-300:]
        try:
            save_json(LOG_FILE, {"updated": now_str(), "lines": LOGS})
        except Exception:
            pass
    if task_id:
        with TASK_LOCK:
            t = TASKS.get(task_id)
            if t is not None:
                t.setdefault("log", []).append(line)
                t["log"] = t["log"][-200:]

LOG_LOCK = threading.Lock()
LOGS = load_json(LOG_FILE, {}).get("lines", [])

# ---------------------------------------------------------------- 后台任务
TASKS = {}          # id -> {"kind","account","status","log","started","finished","exit_code","report"}
TASK_LOCK = threading.Lock()
TASK_SEQ = [0]
MOCK_PROC = {"proc": None, "lock": threading.Lock()}

def start_mock_ui():
    """懒启动本地 mock TikTok 后台（演示模式用）。"""
    with MOCK_PROC["lock"]:
        p = MOCK_PROC["proc"]
        if p is not None and p.poll() is None:
            return True
        try:
            MOCK_PROC["proc"] = subprocess.Popen(
                [PY, str(SCRIPTS / "mock_tiktok_ui.py"), "--port", str(MOCK_PORT)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.8)
            log("演示模式：本地模拟后台已启动（不连接真实 TikTok）")
            return True
        except Exception as e:
            log(f"演示模式启动失败：{e}")
            return False

def run_task(kind, account, extra=None):
    """后台跑一条脚本命令（scan / clean / login），日志实时进 task。"""
    extra = extra or {}
    with TASK_LOCK:
        TASK_SEQ[0] += 1
        task_id = f"t{TASK_SEQ[0]}"
        TASKS[task_id] = {"id": task_id, "kind": kind, "account": account or "全部账号",
                          "status": "running", "log": [], "started": now_str()}
    threading.Thread(target=_worker, args=(task_id, kind, account, extra), daemon=True).start()
    return task_id

def _worker(task_id, kind, account, extra):
    cmd = [PY, str(SCRIPTS / "tiktok_browser_cleaner.py"), kind]
    if extra.get("demo"):
        if not start_mock_ui():
            with TASK_LOCK:
                TASKS[task_id]["status"] = "error"
            log("无法启动演示模式", task_id)
            return
        cmd += ["--base-url", f"http://127.0.0.1:{MOCK_PORT}"]
    if account:
        cmd += ["--account", account]
    if kind == "clean":
        cmd += ["--confirm"]
    if kind == "discover":
        # 真实后台抓广告组：用有头窗口（headless 易触发风控），并把结果自动登记
        cmd += ["--save", "--visible"]
    if extra.get("stuck_hours"):
        cmd += ["--stuck-hours", str(int(extra["stuck_hours"]))]
    cmd += ["--report-dir", str(REPORTS_DIR), "--state", str(STATE_DIR / "processed.json")]
    log(f"启动任务：{' '.join(cmd[1:3])} {account or ''}", task_id)
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", cwd=str(SCRIPTS))
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                log(line, task_id)
        proc.wait()
        with TASK_LOCK:
            t = TASKS[task_id]
            t["status"] = "done" if proc.returncode == 0 else "error"
            t["exit_code"] = proc.returncode
            t["finished"] = now_str()
        log(f"任务结束（退出码 {proc.returncode}）", task_id)
    except Exception as e:
        with TASK_LOCK:
            TASKS[task_id]["status"] = "error"
            TASKS[task_id]["finished"] = now_str()
        log(f"任务异常：{e}", task_id)

# ---------------------------------------------------------------- 数据读取与统计
def read_accounts():
    return load_json(ACCOUNTS_FILE, {"accounts": []}).get("accounts", [])

def read_inbox():
    """最近 20 条网页留言（AI 助手同步入口）。"""
    notes = load_json(INBOX_FILE, {"notes": []}).get("notes", [])
    return notes[-20:]

def read_config():
    cfg = load_json(CONFIG_FILE, {})
    tok = str(cfg.get("token") or "")
    if tok:
        cfg["token_masked"] = tok[:6] + "****" + tok[-4:]
    return cfg

def list_reports():
    out = []
    if REPORTS_DIR.exists():
        for f in sorted(REPORTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if f.name.endswith("_state.json"):
                continue
            out.append({"name": f.name, "time": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")})
    return out

def read_latest_report():
    """最近一份 scan/clean 报告内容（供页面表格展示）。"""
    for meta in list_reports():
        name = meta["name"]
        if name.startswith(("scan_", "browser_scan_", "clean_", "browser_clean_")):
            data = load_json(REPORTS_DIR / name, [])
            return {"file": name, "time": meta["time"], "rows": data if isinstance(data, list) else []}
    return None

def stats():
    s = {"accounts": len(read_accounts()),
         "logged_in": sum(1 for a in read_accounts() if a.get("login_done")),
         "pending": 0, "deleted": 0, "latest": read_latest_report()}
    rep = s["latest"]
    if rep:
        for r in rep["rows"]:
            if isinstance(r, dict):
                if r.get("status") in ("CANDIDATE", "REJECTED"):
                    s["pending"] += 1
                if r.get("action") in ("DELETED", "deleted"):
                    s["deleted"] += 1
    dl = load_json(STATE_DIR / "delete_log.json", {})
    s["deleted"] += len(dl) if isinstance(dl, dict) else (len(dl) if isinstance(dl, list) else 0)
    return s

# ---------------------------------------------------------------- HTTP 服务
class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            html = (HERE / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
        elif path == "/api/state":
            with TASK_LOCK:
                tasks = [dict(t) for t in TASKS.values()]
            self._send({
                "accounts": read_accounts(),
                "config": read_config(),
                "env": {"playwright_ok": PLAYWRIGHT_OK, "python": PY,
                        "server_time": now_str(), "port": PORT},
                "stats": stats(),
                "reports": list_reports()[:20],
                "tasks": tasks,
                "logs": LOGS[-60:],
                "inbox": read_inbox(),
            })
        elif path == "/api/account":
            self._send({"accounts": read_accounts()})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        body = self._read_body()
        if path == "/api/account":
            name = str(body.get("name") or "").strip()
            aid = str(body.get("advertiser_id") or "").strip()
            parent = str(body.get("parent") or "").strip()
            if not name or not re.fullmatch(r"\d{10,25}", aid):
                self._send({"error": "名称不能为空，广告主 ID 必须是 10~25 位数字（链接里 aadvid= 后面的数字）"}, 400)
                return
            accounts = read_accounts()
            for a in accounts:
                if a.get("advertiser_id") == aid or a.get("name") == name:
                    self._send({"error": f"该账号已登记过（{a.get('name')}）"}, 400)
                    return
            if parent:
                master = next((a for a in accounts if a.get("name") == parent), None)
                if not master:
                    self._send({"error": f"总账号「{parent}」不存在，请先登记总账号，再登记它的广告组"}, 400)
                    return
                accounts.append({"name": name, "advertiser_id": aid,
                                 "profile": master.get("profile"),
                                 "parent": parent,
                                 "login_done": bool(master.get("login_done")),
                                 "note": f"挂靠在总账号「{parent}」下，共享登录态（无需单独登录）"})
                log(f"网页登记广告组：{name}（{aid}）→ 总账号「{parent}」")
            else:
                accounts.append({"name": name, "advertiser_id": aid,
                                 "profile": str(DATA / "profiles" / ("account_" + str(len(accounts) + 1))),
                                 "login_done": False, "note": "由网页控制台登记"})
                log(f"网页登记新账号：{name}（{aid}）")
            save_json(ACCOUNTS_FILE, {"accounts": accounts})
            self._send({"ok": True, "accounts": accounts})
        elif path == "/api/scan":
            account = body.get("account") or None
            demo = bool(body.get("demo"))
            stuck = int(body.get("stuck_hours") or 24)
            tid = run_task("scan", account, {"demo": demo, "stuck_hours": stuck})
            self._send({"ok": True, "task_id": tid})
        elif path == "/api/login":
            account = body.get("account")
            if not account:
                self._send({"error": "请指定要登录的账号"}, 400)
                return
            tid = run_task("init", account, {"stuck_hours": 24})
            log(f"已为该账号打开登录窗口，请在浏览器窗口里完成登录", tid)
            self._send({"ok": True, "task_id": tid})
        elif path == "/api/discover":
            # 发现总账号下的广告组：会弹出浏览器窗口自动抓取，抓到的广告组自动登记（共享登录态）
            account = body.get("account") or None
            tid = run_task("discover", account, {})
            log(f"已启动广告组发现（{account or '全部已登录账号'}），浏览器窗口会自动打开，抓完自动关闭", tid)
            self._send({"ok": True, "task_id": tid})
        elif path == "/api/note":
            # 网页留言板：留言写入 inbox.json，AI 助手下次对话时读取该文件即可同步看到
            text = str(body.get("text") or "").strip()
            if not text:
                self._send({"error": "留言内容不能为空"}, 400)
                return
            if len(text) > 500:
                self._send({"error": "留言太长了（最多 500 字）"}, 400)
                return
            notes = load_json(INBOX_FILE, {"notes": []}).get("notes", [])
            notes.append({"time": now_str(), "text": text})
            save_json(INBOX_FILE, {"notes": notes[-100:]})
            log(f"收到网页留言：{text[:60]}")
            self._send({"ok": True, "notes": notes[-20:]})
        elif path == "/api/clean":
            # 危险操作：必须显式输入「删除」二字（前端 + 后端双重校验）
            if str(body.get("confirm_text") or "").strip() != "删除":
                self._send({"error": "确认文字不正确：必须输入「删除」两个字才会执行"}, 400)
                return
            account = body.get("account") or None
            demo = bool(body.get("demo"))
            tid = run_task("clean", account, {"demo": demo})
            log(f"⚠️ 已通过页面确认，执行删除（{'演示' if demo else '真实'}，账号：{account or '全部'}）", tid)
            self._send({"ok": True, "task_id": tid})
        else:
            self._send({"error": "not found"}, 404)

    def log_message(self, *a):
        pass

# ---------------------------------------------------------------- 启动
def main():
    os.makedirs(DATA, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"TikTok 卡审视频清理控制台已启动：http://127.0.0.1:{PORT}", flush=True)
    print(f"数据目录：{DATA}", flush=True)
    print(f"扫描引擎：{PY}（playwright {'可用' if PLAYWRIGHT_OK else '未安装'}）", flush=True)
    if not os.environ.get("NO_OPEN_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        p = MOCK_PROC["proc"]
        if p is not None and p.poll() is None:
            p.terminate()

if __name__ == "__main__":
    main()
