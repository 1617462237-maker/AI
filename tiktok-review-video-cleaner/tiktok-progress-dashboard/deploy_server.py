# -*- coding: utf-8 -*-
"""TikTok 违规素材清理 · 实时进度监控台（线上部署版，2026-12-03）。

单文件 Python HTTP 服务，零依赖，部署到云端后提供：
  GET  /              -> 实时监控台网页（每 2.5s 轮询 /api/progress 自动刷新）
  GET  /api/progress  -> 内存中的最新进度 JSON（由本机推送器上报）
  GET  /healthz       -> 健康检查
  POST /api/push      -> 本机进度推送入口（需 ?token= 或 X-Push-Token 校验）

数据链路：本机 batch_clean_groups.py 写 reports/progress.json
        -> 本机 progress_pusher.py 每 3s POST 到本服务 /api/push
        -> 网页轮询 /api/progress 展示实时进度。
"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PUSH_TOKEN = "tkclean-2026-live"          # 推送校验 token（仅防误写）
PORT = int(os.environ.get("PORT", "3000"))

_state = {"data": None, "last_push": None, "started_at": time.time()}
_lock = threading.Lock()

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TikTok 素材清理 · 实时监控台</title>
<style>
:root{
  --bg:#0b0f19; --panel:#131a2a; --panel2:#0f1524; --line:#22304d;
  --txt:#e8eefc; --sub:#8fa3c8; --dim:#5b6f94;
  --ok:#2dd4a7; --ok-bg:rgba(45,212,167,.12);
  --warn:#f5b544; --warn-bg:rgba(245,181,68,.12);
  --err:#ff5f6d; --err-bg:rgba(255,95,109,.12);
  --run:#4da3ff; --run-bg:rgba(77,163,255,.12);
  --done:#7d8db4; --done-bg:rgba(125,141,180,.14);
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--txt);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;min-height:100vh;padding:20px 14px 40px}
.wrap{max-width:1060px;margin:0 auto}
header{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;margin-bottom:14px}
h1{font-size:20px;font-weight:700;display:flex;align-items:center;gap:8px}
.dot{width:10px;height:10px;border-radius:50%;background:var(--warn);display:inline-block;animation:pulse 1.6s infinite}
.dot.on{background:var(--ok);animation:none}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.badge{font-size:12px;padding:4px 10px;border-radius:99px;font-weight:600}
.badge.run{background:var(--run-bg);color:var(--run)}
.badge.done{background:var(--ok-bg);color:var(--ok)}
.badge.err{background:var(--err-bg);color:var(--err)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-bottom:14px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.stat .k{font-size:12px;color:var(--sub)}
.stat .v{font-size:22px;font-weight:700;margin-top:2px}
.stat .v.ok{color:var(--ok)} .stat .v.warn{color:var(--warn)} .stat .v.err{color:var(--err)} .stat .v.run{color:var(--run)}
.meta{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:var(--sub);margin-bottom:14px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 16px;position:relative;overflow:hidden}
.card::before{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--run)}
.card.done::before{background:var(--ok)}
.card.err::before{background:var(--err)}
.card .top{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.card .name{font-size:15px;font-weight:700}
.card .aid{font-size:11px;color:var(--dim);margin-top:3px;font-family:Consolas,monospace;word-break:break-all}
.cbadge{font-size:11px;padding:3px 9px;border-radius:99px;font-weight:600;white-space:nowrap}
.cbadge.run{background:var(--run-bg);color:var(--run)}
.cbadge.done{background:var(--ok-bg);color:var(--ok)}
.cbadge.wait{background:var(--warn-bg);color:var(--warn)}
.cbadge.err{background:var(--err-bg);color:var(--err)}
.cbadge.idle{background:var(--done-bg);color:var(--done)}
.msg{font-size:12px;color:var(--sub);margin-top:8px;line-height:1.5;min-height:18px;word-break:break-all}
.nums{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:10px}
.num{background:var(--panel2);border-radius:10px;padding:7px 6px;text-align:center}
.num .v{font-size:16px;font-weight:700}
.num .k{font-size:10px;color:var(--dim);margin-top:1px}
.num .v.del{color:var(--ok)} .num .v.tgt{color:var(--warn)} .num .v.skp{color:var(--done)} .num .v.fail{color:var(--err)}
.bar{height:5px;background:var(--panel2);border-radius:99px;margin-top:10px;overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,#4da3ff,#2dd4a7);border-radius:99px;transition:width .6s}
.empty{background:var(--panel);border:1px dashed var(--line);border-radius:14px;padding:46px 20px;text-align:center;color:var(--sub)}
.empty .big{font-size:34px;margin-bottom:10px}
.empty p{font-size:14px;line-height:1.8}
.foot{text-align:center;font-size:11px;color:var(--dim);margin-top:18px}
@media (prefers-color-scheme: light){
  :root{--bg:#f2f5fa;--panel:#ffffff;--panel2:#eef2f8;--line:#d9e2f0;--txt:#16213a;--sub:#4a5f85;--dim:#8ba0c4;
        --ok:#0aa57c;--ok-bg:rgba(10,165,124,.12);--warn:#c98a12;--warn-bg:rgba(201,138,18,.12);
        --err:#e04452;--err-bg:rgba(224,68,82,.1);--run:#2f7be0;--run-bg:rgba(47,123,224,.12);--done:#5f7497;--done-bg:rgba(95,116,151,.12)}
}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1><span class="dot" id="dot"></span> TikTok 素材清理 · 实时监控台</h1>
    <span class="badge" id="badge">等待数据…</span>
  </header>

  <div class="stats" id="stats"></div>
  <div class="meta" id="meta"></div>
  <div class="cards" id="cards"></div>

  <div class="foot">页面每 2.5 秒自动刷新 · 数据由本机清理任务实时推送</div>
</div>

<script>
var STAGE_ORDER=['collecting','scanning','checking','deleting','verify','cool','done'];
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function fmt(s){return String(s==null?'':s)}
function stageBadge(a){
  var st=a.stage||'';
  if(st==='done')return '<span class="cbadge done">已完成</span>';
  if(st==='cool')return '<span class="cbadge wait">冷却等待中</span>';
  if(st==='err'||st==='login_failed')return '<span class="cbadge err">异常</span>';
  if(st)return '<span class="cbadge run">'+esc(a.status_text||'运行中')+'</span>';
  return '<span class="cbadge idle">等待启动</span>';
}
function render(p){
  var data=p && p.data;
  var dot=document.getElementById('dot'),badge=document.getElementById('badge');
  if(!data){
    dot.className='dot';badge.className='badge err';badge.textContent='等待本机数据推送…';
    document.getElementById('stats').innerHTML='';
    document.getElementById('meta').innerHTML='';
    document.getElementById('cards').innerHTML='<div class="empty"><div class="big">📡</div><p>还没有收到进度数据。<br>清理任务运行后，本机会自动把进度推送到这里，<br>页面会实时自动更新，无需手动刷新。</p></div>';
    return;
  }
  var meta=data.meta||{},accs=data.accounts||{};
  var names=Object.keys(accs).sort(function(a,b){
    return (STAGE_ORDER.indexOf(accs[a].stage)+9)%10 - (STAGE_ORDER.indexOf(accs[b].stage)+9)%10;
  });
  var doneAll=!!meta.done;
  var runN=0;names.forEach(function(n){if(accs[n].stage!=='done')runN++});
  dot.className=doneAll||runN===0?'dot on':'dot';
  badge.className=doneAll||runN===0?'badge done':'badge run';
  badge.textContent=doneAll?'任务已全部结束':'任务进行中 · '+runN+' 个账号';
  var sum={del:0,tgt:0,skp:0,fail:0,risk:0,login:0,mat:0};
  names.forEach(function(n){var a=accs[n];
    sum.del+=a.deleted||0;sum.tgt+=a.targets||0;sum.skp+=a.skipped_in_use||0;
    sum.fail+=a.failed||0;sum.risk+=(a.risk_control||0)+(a.risk||0);sum.login+=a.login_failed||0;sum.mat+=a.materials||0});
  document.getElementById('stats').innerHTML=
    '<div class="stat"><div class="k">已删除素材</div><div class="v ok">'+sum.del+'</div></div>'+
    '<div class="stat"><div class="k">待删目标</div><div class="v warn">'+sum.tgt+'</div></div>'+
    '<div class="stat"><div class="k">被引用跳过</div><div class="v">'+sum.skp+'</div></div>'+
    '<div class="stat"><div class="k">验证失败</div><div class="v '+(sum.fail?'err':'')+'">'+sum.fail+'</div></div>'+
    '<div class="stat"><div class="k">风控/登录失效</div><div class="v '+(sum.risk+sum.login?'err':'')+'">'+(sum.risk+sum.login)+'</div></div>'+
    '<div class="stat"><div class="k">素材库总量</div><div class="v run">'+sum.mat+'</div></div>';
  document.getElementById('meta').innerHTML=
    '<span>开始时间：'+esc(meta.started_at)+'</span>'+
    '<span>最后更新：'+esc(data.updated_at||meta.updated_at||'-')+'</span>'+
    (p.last_push?'<span>最近推送：'+esc(p.last_push)+'</span>':'')+
    '<span>账号总数：'+(meta.total||names.length)+'</span>';
  var html='';
  names.forEach(function(n){var a=accs[n];
    var st=a.stage||'';var barW=0;
    if(st==='done')barW=100;
    else{var r=a.round||1,rmax=8;barW=Math.max(4,Math.min(100,(r-1)/rmax*100+8))}
    var del=a.deleted||0,fail=a.failed||0;
    html+='<div class="card '+(st==='done'?'done':(st==='err'||st==='login_failed'?'err':''))+'">'
      +'<div class="top"><div><div class="name">'+esc(n)+'</div><div class="aid">'+esc(a.aadvid)+'</div></div>'+stageBadge(a)+'</div>'
      +'<div class="msg">'+esc(a.msg||a.status_text||'')+'</div>'
      +'<div class="nums">'
      +'<div class="num"><div class="v del">'+del+'</div><div class="k">已删除</div></div>'
      +'<div class="num"><div class="v tgt">'+(a.targets||0)+'</div><div class="k">待删目标</div></div>'
      +'<div class="num"><div class="v skp">'+(a.skipped_in_use||0)+'</div><div class="k">引用跳过</div></div>'
      +'<div class="num"><div class="v fail">'+fail+'</div><div class="k">验证失败</div></div>'
      +'</div>'
      +(st==='done'?'':'<div class="bar"><i style="width:'+barW+'%"></i></div>')
      +'</div>';
  });
  document.getElementById('cards').innerHTML=html;
}
function poll(){
  fetch('/api/progress?t='+Date.now(),{cache:'no-store'})
    .then(function(r){return r.json()})
    .then(render)
    .catch(function(){});
}
poll();setInterval(poll,2500);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/progress":
            with _lock:
                payload = {
                    "data": _state["data"],
                    "last_push": _state["last_push"],
                    "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "uptime_s": int(time.time() - _state["started_at"]),
                }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", body)
        elif path in ("/", "/index.html", "/progress.html"):
            self._send(200, "text/html; charset=utf-8", DASHBOARD_HTML.encode("utf-8"))
        elif path == "/healthz":
            self._send(200, "text/plain; charset=utf-8", b"ok")
        else:
            self._send(404, "text/plain; charset=utf-8", b"not found")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/push":
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        # token 校验：?token=xxx 或 X-Push-Token 头
        qs = ""
        if "?" in self.path:
            qs = self.path.split("?", 1)[1]
        qs_ok = any(kv.split("=", 1)[0] == "token" and kv.split("=", 1)[-1] == PUSH_TOKEN
                    for kv in qs.split("&") if "=" in kv)
        hdr_ok = self.headers.get("X-Push-Token") == PUSH_TOKEN
        if not (qs_ok or hdr_ok):
            self._send(403, "text/plain; charset=utf-8", b"forbidden")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            assert isinstance(data, dict)
        except Exception:
            self._send(400, "text/plain; charset=utf-8", b"bad json")
            return
        with _lock:
            _state["data"] = data
            _state["last_push"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._send(200, "application/json; charset=utf-8", b'{"ok":true}')

    def log_message(self, *args):  # 静默访问日志
        pass


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("TikTok progress dashboard listening on 0.0.0.0:%d" % PORT, flush=True)
    srv.serve_forever()
