#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""易投(ejcop)素材库操作工具

依赖 browser-agent 的浏览器控制服务（serve + launch 后可用）。
所有网站写操作都必须在调用方显式给出精确目标路径 / 精确文件 ID 的前提下执行。

子命令：
  session                     检查控制服务与登录态
  dirid   <path>              解析目录路径 -> userFileId
  ls      <path|id>           列出目录内容（自动翻页）
  upload  --target <path> --local <dir|file> [--ext mp4]
  verify  --target <path> --local <dir> [--ext mp4]
  move    --target <path> --ids <id,id,...>
  mkdir   --parent <path|id> --name <name>
  mkdramas --parent <path|id> --names <json文件> [--subs 国内,国外]
  rename  --id <id> --name <新名>
  renamedramas --parent <path|id> --map <json文件 {"旧名":"新名"}>
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

AG = r"C:\Users\HP\.workbuddy\skills\browser-agent\scripts\browser_agent.py"
PY = r"C:\Users\HP\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
PROFILE = "C:/Users/HP/.browser_profiles/adinte"
DRIVE = "https://adinte.ejcop.com/asset/drive"

JS_PRE = """
(async () => {
  const tok = document.cookie.split('; ').find(x => x.startsWith('International-Admin-Token='));
  const v = tok ? tok.split('=')[1] : '';
  const H = { 'International-Admin-Token': v, 'Authorization': 'Bearer ' + v };
  async function get(u) {
    const r = await fetch(u, { credentials: 'include', headers: H });
    return await r.json();
  }
  async function post(u, body) {
    const r = await fetch(u, {
      method: 'POST', credentials: 'include',
      headers: Object.assign({ 'Content-Type': 'application/json' }, H),
      body: JSON.stringify(body)
    });
    return { status: r.status, text: await r.text() };
  }
  async function listAll(pid, dirsOnly) {
    let out = [], page = 1;
    while (page <= 50) {
      const j = await get('/prod-api/assets/drive/files?parentId=' + pid +
        '&pageNum=' + page + '&pageSize=100&dirsOnly=' + (dirsOnly ? 'true' : 'false'));
      const rows = j.rows || [];
      out = out.concat(rows);
      if (rows.length < 100 || out.length >= (j.total || 0)) break;
      page++;
    }
    return out;
  }
"""


def call(method, params):
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(params, f, ensure_ascii=False)
        r = subprocess.run([PY, AG, "call", method, "@" + path],
                           capture_output=True, text=True, encoding="utf-8")
    finally:
        os.unlink(path)
    out = (r.stdout or "").strip().splitlines()
    if not out:
        return {"ok": False, "error": ((r.stdout or "") + (r.stderr or ""))[:800]}
    try:
        return json.loads(out[-1])
    except Exception:
        return {"ok": False, "error": out[-1][:800]}


def api(js):
    r = call("eval", {"js": js})
    v = r.get("result")
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return v
    return v


def die(msg, code=1):
    print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
    sys.exit(code)


_GIT_BASH_PREFIX = re.compile(
    r"^[A-Za-z]:[/\\].*?[/\\](?:PortableGit|Git)(?: \(x86\))?[/\\](.+)$")


def normalize_target(p):
    """修掉 Git Bash 把 /海外漫剧/... 转成 <Git安装目录>/海外漫剧/... 的问题。"""
    p = str(p or "").replace("\\", "/")
    m = _GIT_BASH_PREFIX.match(p)
    if m:
        p = "/" + m.group(1)
    return p


def wait_page(timeout=20):
    """等页面树加载出来。"""
    for _ in range(timeout * 2):
        r = api("!!document.querySelector('[role=treeitem]')")
        if r is True:
            return True
        time.sleep(0.5)
    return False


# ---------------- session ----------------

def cmd_session(args):
    h = call("health", {})
    info = {"service": h}
    u = api("location.href")
    info["url"] = u
    info["logged_in"] = bool(api(
        "document.cookie.includes('International-Admin-Token=')"))
    info["tree"] = bool(api("!!document.querySelector('[role=treeitem]')"))
    print(json.dumps(info, ensure_ascii=False, indent=2))


# ---------------- dirid ----------------

def resolve_dir(path):
    path = normalize_target(path)
    js = JS_PRE + """
  const parts = __PATH__.split('/').filter(Boolean);
  let parent = '0';
  const walked = [];
  for (const name of parts) {
    const rows = await listAll(parent, true);
    const row = rows.find(x => x.fileName === name);
    if (!row) return JSON.stringify({ error: 'not found', at: name, walked: walked, siblings: rows.map(x => x.fileName).slice(0, 40) });
    parent = String(row.userFileId);
    walked.push(name);
  }
  return JSON.stringify({ id: parent, path: '/' + walked.join('/') });
})()
"""
    js = js.replace("__PATH__", json.dumps(path, ensure_ascii=False))
    return api(js)


def cmd_dirid(args):
    args.path = normalize_target(args.path)
    r = resolve_dir(args.path)
    if isinstance(r, dict) and r.get("error"):
        print(json.dumps({"ok": False, **r}, ensure_ascii=False, indent=2))
        sys.exit(2)
    print(json.dumps({"ok": True, **(r or {})}, ensure_ascii=False, indent=2))


# ---------------- ls ----------------

def list_dir(pid, dirs_only=False):
    js = JS_PRE + """
  const rows = await listAll(__PID__, __DIRS__);
  return JSON.stringify(rows.map(x => ({
    id: String(x.userFileId),
    name: x.fileName,
    ext: x.extendName || '',
    isDir: x.isDir ? 1 : 0,
    size: x.fileSize || 0,
    time: x.uploadTime || ''
  })));
})()
"""
    js = js.replace("__PID__", json.dumps(str(pid)))
    js = js.replace("__DIRS__", "true" if dirs_only else "false")
    r = api(js)
    return r if isinstance(r, list) else []


def cmd_ls(args):
    args.target = normalize_target(args.target)
    pid = args.target
    if not pid.isdigit():
        d = resolve_dir(pid)
        if isinstance(d, dict) and d.get("error"):
            print(json.dumps({"ok": False, **d}, ensure_ascii=False, indent=2))
            sys.exit(2)
        pid = d["id"]
    rows = list_dir(pid, args.dirs_only)
    if args.files_only:
        rows = [r for r in rows if not r["isDir"]]
    print(json.dumps({"ok": True, "id": pid, "count": len(rows), "rows": rows},
                     ensure_ascii=False, indent=2))


# ---------------- upload ----------------

def collect_local(local, ext):
    if os.path.isfile(local):
        return [local]
    if not os.path.isdir(local):
        die("local path not found: " + local)
    exts = tuple("." + e.strip().lower() for e in ext.split(","))
    fs = [os.path.join(local, f) for f in sorted(os.listdir(local))
          if f.lower().endswith(exts)]
    return fs


def close_upload_dialog():
    """关掉所有上传面板（新版面板在 DOM 里会残留多份）。"""
    api("(()=>{let n=0;document.querySelectorAll('[data-testid=drive-dialog-upload]')"
        ".forEach(d=>{const c=[...d.querySelectorAll('button')]"
        ".find(x=>x.textContent.trim()==='取消');"
        "if(c){c.click();n++;}else{const x=d.querySelector('.el-dialog__headerbtn');"
        "if(x){x.click();n++;}}});return 'closed:'+n})()")
    time.sleep(0.8)


def at_target(target):
    """判断当前目录是否就是目标目录（新版用 .drive-main-head 面包屑）。"""
    js = ("(()=>{const h=document.querySelector('.drive-main-head');"
          "if(h){const parts=h.innerText.split('\\n').map(s=>s.trim())"
          ".filter(s=>s&&s!=='/');"
          "if('/'+parts.join('/')===__T__)return true;}"
          "return document.body.innerText.includes('上传到 '+__T__)"
          "||document.body.innerText.includes('保存到 '+__T__);})()")
    js = js.replace("__T__", json.dumps(target, ensure_ascii=False))
    return api(js) is True


def jump_to(target):
    """在页面上用路径跳转切到目标目录。返回是否成功。"""
    if at_target(target):
        return True
    for attempt in range(3):
        close_upload_dialog()
        api("(()=>{const b=document.querySelector('button[aria-label=\"编辑路径并跳转\"]');"
            "if(b)b.click();return 'ok'})()")
        time.sleep(0.5)
        call("fill", {"selector": 'input[aria-label="输入文件夹路径"]', "text": target})
        api("(()=>{const b=[...document.querySelectorAll('[aria-label=路径跳转] button')]"
            ".find(x=>x.textContent.trim()==='跳转');if(b)b.click();return 'ok'})()")
        time.sleep(2.5)
        if at_target(target):
            return True
    return False


def wait_upload_done(max_sec=900, step=8):
    """轮询上传队列，直到没有排队中/上传中。

    僵死任务（页面刷新后丢文件句柄、显示「本页未持有原文件」）不再无限等：
    把它们计入失败并视为已结束。
    """
    last = {}
    prev = None
    stall = 0
    for _ in range(max(1, max_sec // step)):
        time.sleep(step)
        st = api("(()=>{const t=document.body.innerText;"
                 "return JSON.stringify({"
                 "q:(t.match(/排队中/g)||[]).length,"
                 "u:(t.match(/上传中/g)||[]).length,"
                 "f:(t.match(/上传失败|上传出错/g)||[]).length,"
                 "s:(t.match(/本页未持有原文件/g)||[]).length"
                 "})})()")
        if not isinstance(st, dict):
            continue
        last = st
        if not st.get("q") and not st.get("u"):
            return last
        if st.get("s"):
            # 有僵死任务：队列不会自己动，直接收工，把僵死数计入失败
            last["f"] = (last.get("f") or 0) + last.get("s", 0)
            return last
        cur = (st.get("q"), st.get("u"), st.get("f"))
        if cur == prev:
            stall += 1
            if stall >= 12:  # 约 96 秒完全没变化，判定卡死
                return last
        else:
            stall = 0
            prev = cur
    return last


def cmd_upload(args):
    args.target = normalize_target(args.target)
    files = collect_local(args.local, args.ext)
    if not files:
        die("no matching files under: " + args.local)

    d = resolve_dir(args.target)
    if isinstance(d, dict) and d.get("error"):
        die("target dir not found: %s (at %s)" % (args.target, d.get("at")))

    if not wait_page():
        die("page tree not ready, check login / browser session")

    if not jump_to(args.target):
        die("path jump failed: " + args.target)

    # 打开上传面板：先清掉所有残留面板，再点工具栏上传按钮，等目标路径出现
    close_upload_dialog()
    panel_ok = False
    for attempt in range(3):
        api("(()=>{const b=[...document.querySelectorAll('button')]"
            ".find(x=>((x.getAttribute('title')||'').startsWith('上传到'))"
            "||x.getAttribute('aria-label')==='上传素材');"
            "if(b)b.click();return 'ok'})()")
        for _ in range(20):
            time.sleep(0.5)
            panel = api("(()=>{const ds=[...document.querySelectorAll('[data-testid=drive-dialog-upload]')]"
                        ".filter(d=>d.getClientRects().length>0);"
                        "if(!ds.length)return '';"
                        "const d=ds[ds.length-1];"
                        "const hasPick=!![...d.querySelectorAll('button')]"
                        ".find(x=>x.textContent.trim()==='选择文件');"
                        "d.setAttribute('data-up-panel','1');"
                        "return (hasPick?'PICK|':'NOPICK|')+d.innerText})()")
            if isinstance(panel, str) and panel.startswith("PICK|") \
                    and args.target in panel:
                panel_ok = True
                break
        if panel_ok:
            break
        close_upload_dialog()
    if not panel_ok:
        close_upload_dialog()
        die("upload panel not ready / path mismatch for: " + args.target)

    up = call("upload_files", {
        "selector": '[data-up-panel="1"] button:has-text("选择文件")',
        "files": files,
    })
    if not up.get("ok"):
        close_upload_dialog()
        die("file injection failed: " + json.dumps(up, ensure_ascii=False)[:300])

    # 新版面板选完文件不会自动开始，需要点「开始上传」
    time.sleep(0.8)
    started = api("(()=>{const d=document.querySelector('[data-up-panel=\"1\"]');"
                  "if(!d)return 'no-panel';"
                  "const b=[...d.querySelectorAll('button')]"
                  ".find(x=>x.textContent.trim()==='开始上传');"
                  "if(!b)return 'no-btn';"
                  "if(b.disabled)return 'disabled';b.click();return 'clicked'})()")
    if started == "disabled":
        close_upload_dialog()
        die("start upload button disabled (files not accepted)")
    time.sleep(1.0)

    st = wait_upload_done(args.timeout)
    queue_seen = bool(isinstance(st, dict) and (st.get("q") or st.get("u") or st.get("f")))
    if not queue_seen:
        # 队列刷新有延迟，也可能小文件瞬间传完；这里不判失败，交给 verify 定论
        time.sleep(2)
        st2 = api("(()=>{const t=document.body.innerText;return JSON.stringify({"
                  "q:(t.match(/排队中/g)||[]).length,"
                  "u:(t.match(/上传中/g)||[]).length,"
                  "f:(t.match(/上传失败|上传出错/g)||[]).length})})()")
        if isinstance(st2, dict) and (st2.get("q") or st2.get("u") or st2.get("f")):
            st = wait_upload_done(args.timeout)
            queue_seen = True
    print(json.dumps({"ok": True, "injected": len(files), "target": args.target,
                      "started": started, "queue_seen": queue_seen, "state": st},
                     ensure_ascii=False, indent=2))


# ---------------- verify ----------------

def cmd_verify(args):
    args.target = normalize_target(args.target)
    files = collect_local(args.local, args.ext)
    if not files:
        die("no matching files under: " + args.local)

    d = resolve_dir(args.target)
    if isinstance(d, dict) and d.get("error"):
        die("target dir not found: " + args.target)
    pid = d["id"]

    rows = list_dir(pid, False)
    site = {}
    for r in rows:
        if r["isDir"]:
            continue
        site[r["name"]] = r

    local_names = []
    for f in files:
        n = os.path.basename(f)
        for e in tuple("." + x.strip().lower() for x in args.ext.split(",")):
            if n.lower().endswith(e):
                n = n[: -len(e)]
                break
        local_names.append(n)

    missing = [n for n in local_names if n not in site]
    present = [n for n in local_names if n in site]
    print(json.dumps({
        "ok": len(missing) == 0,
        "target": args.target,
        "dir_id": pid,
        "local_count": len(local_names),
        "site_file_count": len(site),
        "present": len(present),
        "missing_count": len(missing),
        "missing": missing,
    }, ensure_ascii=False, indent=2))
    if missing:
        sys.exit(3)


# ---------------- mkdir ----------------

def create_dir(parent_id, name):
    js = JS_PRE + """
  const r = await post('/prod-api/assets/drive/directories',
    { targetParentId: __PID__, name: __NAME__ });
  let j = {};
  try { j = JSON.parse(r.text); } catch (e) {}
  const d = j.data || {};
  return JSON.stringify({
    status: r.status, code: j.code, msg: (j.msg || '') + '',
    id: d.userFileId != null ? String(d.userFileId) : '',
    name: d.fileName || '',
    raw: (r.text || '').slice(0, 200)
  });
})()
"""
    js = js.replace("__PID__", json.dumps(str(parent_id)))
    js = js.replace("__NAME__", json.dumps(name, ensure_ascii=False))
    r = api(js)
    if not isinstance(r, dict):
        return {"ok": False, "error": str(r)[:300]}
    ok = r.get("status") == 200 and r.get("code") == 200 and bool(r.get("id"))
    return {"ok": ok, **r}


def rename_file(fid, new_name):
    js = JS_PRE + """
  const r = await fetch('/prod-api/assets/drive/files/' + encodeURIComponent(__ID__) + '/name', {
    method: 'PUT', credentials: 'include',
    headers: Object.assign({ 'Content-Type': 'application/json' }, H),
    body: JSON.stringify({ name: __NAME__ })
  });
  const t = await r.text();
  let j = {};
  try { j = JSON.parse(t); } catch (e) {}
  return JSON.stringify({ status: r.status, msg: (j.msg || '') + '', raw: (t || '').slice(0, 200) });
})()
"""
    js = js.replace("__ID__", json.dumps(str(fid)))
    js = js.replace("__NAME__", json.dumps(new_name, ensure_ascii=False))
    r = api(js)
    if not isinstance(r, dict):
        return {"ok": False, "error": str(r)[:300]}
    ok = r.get("status") == 200
    return {"ok": ok, **r}


def cmd_rename(args):
    r = rename_file(args.id, args.name)
    print(json.dumps({"id": args.id, "name": args.name, **r},
                     ensure_ascii=False, indent=2))
    if not r.get("ok"):
        sys.exit(5)


def cmd_renamedramas(args):
    pid, ppath = parent_id_of(args.parent)
    with open(args.map, "r", encoding="utf-8") as f:
        m = json.load(f)
    if isinstance(m, list):
        m = {x["old"]: x["new"] for x in m}
    existing = {r["name"]: r["id"] for r in list_dir(pid, True)}
    report = []
    for old, new in m.items():
        item = {"old": old, "new": new, "id": existing.get(old, "")}
        if not item["id"]:
            item["ok"] = False
            item["error"] = "old name not found"
            report.append(item)
            continue
        r = rename_file(item["id"], new)
        item["ok"] = r.get("ok")
        if not r.get("ok"):
            item["error"] = r.get("msg") or r.get("raw") or "rename failed"
        report.append(item)
    ok_count = sum(1 for x in report if x.get("ok"))
    print(json.dumps({"parent": ppath, "parentId": pid, "total": len(m),
                      "ok": ok_count, "report": report}, ensure_ascii=False, indent=2))
    if ok_count != len(m):
        sys.exit(5)


def parent_id_of(target):
    target = normalize_target(target)
    if str(target).isdigit():
        return str(target), "/" + str(target)
    d = resolve_dir(target)
    if isinstance(d, dict) and d.get("error"):
        die("parent dir not found: %s (at %s)" % (target, d.get("at")), 2)
    return d["id"], d.get("path", target)


def cmd_mkdir(args):
    pid, ppath = parent_id_of(args.parent)
    r = create_dir(pid, args.name)
    print(json.dumps({"parent": ppath, "parentId": pid, **r},
                     ensure_ascii=False, indent=2))
    if not r.get("ok"):
        sys.exit(5)


def _cn_key(name):
    """把名字里所有中文串成查重键，中英文谁在前都能匹配。"""
    return re.sub(r"[^\u4e00-\u9fff]", "", str(name or ""))


def cmd_mkdramas(args):
    pid, ppath = parent_id_of(args.parent)
    with open(args.names, "r", encoding="utf-8") as f:
        names = json.load(f)
    if isinstance(names, dict):
        names = names.get("names") or names.get("dramas") or []
    subs = [x.strip() for x in args.subs.split(",") if x.strip()] if args.subs else []
    dry = bool(getattr(args, "dry_run", False))

    rows = list_dir(pid, True)
    existing = {r["name"]: r["id"] for r in rows}
    by_cn = {}
    for r in rows:
        k = _cn_key(r["name"])
        if k and k not in by_cn:
            by_cn[k] = (r["name"], r["id"])

    report = []
    for name in names:
        item = {"drama": name, "created": False, "skipped": False,
                "matched_by": "", "id": "", "subs": {}}
        if name in existing:
            item.update(id=existing[name], skipped=True, matched_by="exact")
        else:
            key = _cn_key(name)
            hit = by_cn.get(key) if key else None
            if hit:
                item.update(id=hit[1], skipped=True, matched_by="cn",
                            existing_name=hit[0])
        if not item["id"]:
            if dry:
                item["would_create"] = True
                report.append(item)
                continue
            r = create_dir(pid, name)
            if not r.get("ok"):
                item["error"] = r.get("msg") or r.get("raw") or "create failed"
                report.append(item)
                continue
            item["id"] = r["id"]
            item["created"] = True
            key = _cn_key(name)
            if key:
                by_cn.setdefault(key, (name, item["id"]))
        if dry:
            item["would_check_subs"] = subs
            report.append(item)
            continue
        have = {r["name"] for r in list_dir(item["id"], True)}
        for sub in subs:
            if sub in have:
                item["subs"][sub] = {"ok": True, "exists": True}
                continue
            sr = create_dir(item["id"], sub)
            item["subs"][sub] = {"ok": sr.get("ok"), "id": sr.get("id", ""),
                                 "msg": sr.get("msg", "")}
        report.append(item)

    ok_count = sum(1 for x in report if "error" not in x
                   and all(v.get("ok") for v in x["subs"].values()))
    created = sum(1 for x in report if x.get("created"))
    skipped = sum(1 for x in report if x.get("skipped"))
    print(json.dumps({"parent": ppath, "parentId": pid, "total": len(names),
                      "ok": ok_count, "created": created, "skipped": skipped,
                      "dryRun": dry, "report": report},
                     ensure_ascii=False, indent=2))
    if not dry and ok_count != len(names):
        sys.exit(5)


# ---------------- move ----------------

def cmd_move(args):
    args.target = normalize_target(args.target)
    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    if not ids:
        die("empty ids")
    d = resolve_dir(args.target)
    if isinstance(d, dict) and d.get("error"):
        die("target dir not found: " + args.target)
    js = JS_PRE + """
  const r = await post('/prod-api/assets/drive/files/move',
    { userFileIds: __IDS__, targetParentId: __PID__ });
  return JSON.stringify({ status: r.status, body: r.text.slice(0, 400) });
})()
"""
    js = js.replace("__IDS__", json.dumps(ids))
    js = js.replace("__PID__", json.dumps(str(d["id"])))
    r = api(js)
    ok = isinstance(r, dict) and r.get("status") == 200 and '"code":200' in str(r.get("body", ""))
    print(json.dumps({"ok": ok, "moved": len(ids) if ok else 0, "raw": r},
                     ensure_ascii=False, indent=2))
    if not ok:
        sys.exit(4)


# ---------------- main ----------------

def main():
    p = argparse.ArgumentParser(description="ejcop asset drive tool")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("session")

    s = sub.add_parser("dirid")
    s.add_argument("path")

    s = sub.add_parser("ls")
    s.add_argument("target", help="dir path or numeric id")
    s.add_argument("--dirs-only", action="store_true")
    s.add_argument("--files-only", action="store_true")

    s = sub.add_parser("upload")
    s.add_argument("--target", required=True)
    s.add_argument("--local", required=True)
    s.add_argument("--ext", default="mp4")
    s.add_argument("--timeout", type=int, default=900)

    s = sub.add_parser("verify")
    s.add_argument("--target", required=True)
    s.add_argument("--local", required=True)
    s.add_argument("--ext", default="mp4")

    s = sub.add_parser("move")
    s.add_argument("--target", required=True)
    s.add_argument("--ids", required=True)

    s = sub.add_parser("mkdir")
    s.add_argument("--parent", required=True, help="parent dir path or numeric id")
    s.add_argument("--name", required=True)

    s = sub.add_parser("mkdramas")
    s.add_argument("--parent", required=True, help="parent dir path or numeric id")
    s.add_argument("--names", required=True, help="JSON file with drama name list")
    s.add_argument("--subs", default="国内,国外")
    s.add_argument("--dry-run", action="store_true", help="只预览查重结果，不写入")

    s = sub.add_parser("rename")
    s.add_argument("--id", required=True, help="userFileId of the file/dir")
    s.add_argument("--name", required=True, help="new name")

    s = sub.add_parser("renamedramas")
    s.add_argument("--parent", required=True, help="parent dir path or numeric id")
    s.add_argument("--map", required=True, help='JSON file {"old":"new"} or [{"old","new"}]')

    args = p.parse_args()
    {
        "session": cmd_session,
        "dirid": cmd_dirid,
        "ls": cmd_ls,
        "upload": cmd_upload,
        "verify": cmd_verify,
        "move": cmd_move,
        "mkdir": cmd_mkdir,
        "mkdramas": cmd_mkdramas,
        "rename": cmd_rename,
        "renamedramas": cmd_renamedramas,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
