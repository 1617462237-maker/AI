# -*- coding: utf-8 -*-
"""易创（ec.adsl.cn）接口封装 —— 端原生skill 专用。

统一处理三个坑：
1) MCP 目录查询在目录不存在时返回的是**字符串**（"Error executing tool ..."），不是 dict → 必须兜底；
2) `outputs_save` 的返回不可信（会带无编号的裸名素材）→ 命名一律用 `force_names` 强制重排；
3) 推送接口**不能自动重试**（重试会推重，产生 " (2)" 副本）→ 单次调用 + 缺号补推。
"""
import json, os, re, subprocess, sys, time

EC = r"C:/Users/HP/WorkBuddy/spaces/2026_11_27_14-39-00/ec_probe"
TOKEN_FILE = EC + "/token.txt"


def net_path(p):
    """修正 Git Bash 路径串（MSYS 会把 /海外漫剧/... 转成 C:/.../PortableGit/海外漫剧/...）。"""
    p = (p or "").replace("\\", "/")
    if p.startswith("/"):
        return p
    m = re.search(r"/(海外漫剧/.*)$", p)
    if m:
        return "/" + m.group(1)
    m = re.search(r"^(海外漫剧/.*)$", p)
    if m:
        return "/" + m.group(1)
    return p


def mcp(tool, args, timeout=240, retry=3):
    """只读/幂等接口可用重试；写接口请用 once()"""
    for k in range(retry):
        try:
            r = subprocess.run([sys.executable, "mcp.py", "call", tool, json.dumps(args, ensure_ascii=False)],
                               capture_output=True, text=True, timeout=timeout, cwd=EC)
            return json.loads(r.stdout)
        except Exception:
            if k == retry - 1:
                return {}
            time.sleep(4)
    return {}


def mcp_once(tool, args, timeout=300):
    """写接口单次调用，失败就返回错误，绝不自动重试"""
    try:
        r = subprocess.run([sys.executable, "mcp.py", "call", tool, json.dumps(args, ensure_ascii=False)],
                           capture_output=True, text=True, timeout=timeout, cwd=EC)
        return json.loads(r.stdout)
    except Exception as e:  # noqa: BLE001
        return {"_err": str(e)[:160]}


def clip_params():
    """剪辑固定参数（单一数据源：同目录 config.json）。条数/时长改动只改 config.json"""
    cfg = {"outputCount": 40, "durationMin": 60, "durationMax": 150, "startRepeatLimit": 2,
           "playSpeed": 1.15, "clipModeId": "2113150205380800512", "teamId": 2101602923643408384,
           "durationFilterManual": True, "startRepeatFilterManual": True, "outputCountFilterManual": True}
    try:
        import json as _j, os as _o
        cfg.update(_j.load(open(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "config.json"), encoding="utf-8")))
    except Exception:
        pass
    return cfg


def token():
    try:
        return open(TOKEN_FILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


API_BASE = "https://ec.adsl.cn/prod-api"


def rest(path, params=None, timeout=120):
    """REST 查询（MCP 的 get_material_list 按 dramaId 失效，素材列表走 REST）。
    path 形如 /material/list；params 形如 {"name": "...", "pageNum": 1, "pageSize": 100}。"""
    import urllib.parse
    import urllib.request
    url = API_BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return {"_err": str(e)[:160]}


def task_detail(task_id):
    d = mcp("get_task_task_id", {"task_id": int(task_id)})
    if not isinstance(d, dict):
        d = {}
    return d, (d.get("highlightFragment") or {})


def outputs_of(hf):
    outs = [o for o in (hf.get("outputs") or [])
            if o.get("outputId") and o.get("materialId")]  # 有的输出还没入素材库，materialId 为 None，必须过滤
    outs.sort(key=lambda o: int(o.get("planIndex") or 0))
    return outs


def save_outputs(task_id, output_ids, name_prefix):
    """一次全传（分批会重启编号，产生重复）。返回 saved+updated 原始数组"""
    r = mcp_once("post_tool_highlight_fragment_task_id_outputs_save",
                 {"task_id": int(task_id), "outputIds": [int(x) for x in output_ids],
                  "namePrefix": name_prefix})
    if not isinstance(r, dict):
        return []
    return [x for x in ((r.get("saved") or []) + (r.get("updated") or [])) if isinstance(x, dict)]


def force_names(task_name, outs, log=None):
    """按 planIndex 顺序把输出素材强制命名成 <taskName>-N（1..N）。
    这是避免 ' (2)' 重复副本的关键：不要相信 outputs_save 返回的名字。"""
    mids, names, fixed = [], [], 0
    for k, o in enumerate(outs, 1):
        mid = int(o["materialId"])
        want = "%s-%d" % (task_name, k)
        det = mcp("get_material_material_id", {"material_id": mid})
        if (det.get("name") or "") != want:
            mcp_once("put_material", {"materialId": mid, "version": det.get("version") or 0, "name": want})
            fixed += 1
        mids.append(mid)
        names.append(want)
    if log:
        log("强制命名 %d 条，改写 %d 条" % (len(mids), fixed))
    return mids, names, fixed


def list_dir(path, strict=False):
    """列目录文件。
    目录不存在时接口返回的是**字符串**（"Error executing tool ..."）而不是 dict。
    strict=False：把错误当空目录返回；strict=True：目录不存在抛错（避免误判成「全缺」而重复推）。"""
    out = []
    for p in range(1, 6):
        rr = mcp("get_adint_entries", {"path": net_path(path), "kinds": "file", "pageNum": p, "pageSize": 100})
        if isinstance(rr, str):
            if strict:
                raise RuntimeError("目录查询失败：%s（%s）" % (path, rr[:80]))
            return out
        rows = (rr.get("rows") or []) if isinstance(rr, dict) else []
        out += [(x.get("name") or "") for x in rows if isinstance(x, dict)]
        if len(rows) < 100:
            break
    return out


def list_dirs(path):
    rr = mcp("get_adint_entries", {"path": net_path(path), "kinds": "dir", "pageNum": 1, "pageSize": 100})
    rows = (rr.get("rows") or []) if isinstance(rr, dict) else []
    return [(x.get("name") or "") for x in rows if isinstance(x, dict)]


def nums_in(path, strict=False):
    """返回 (编号集合, 文件数, 重复副本数)。文件名形如 xxx-SYY-261225-38 或 ...-38 (2)
    strict=True 时目录查不到会抛错——「查不到」和「空目录」必须区分，否则会误判成全缺而重复推送。"""
    names = list_dir(path, strict=strict)
    nums, extra = set(), 0
    for n in names:
        m = re.search(r"-(\d+)(?: \((\d+)\))?$", n)
        if m:
            nums.add(int(m.group(1)))
            if m.group(2):
                extra += 1
    return nums, len(names), extra


def push(mids, target_dir, sub_dir=None):
    """单次推送，不自动重试。sub_dir 非空时由平台自动建目录（免易投登录）"""
    args = {"materialIds": [int(x) for x in mids], "targetDir": net_path(target_dir), "appendPusherSuffix": False}
    if sub_dir:
        args["subDir"] = net_path(sub_dir)
    return mcp_once("post_adint_push", args)


def push_missing(mids, names, target_dir, sub_dir=None, log=None, wait=15, rounds=20):
    """只推缺的号：先看**剧目录**里已有编号，缺什么推什么；一批没落地才补推一次（只补缺的那几条）。
    注意：检查的必须是剧目录（target_dir + sub_dir），不是上级根目录，否则会把已有剧当成全缺、重复推。"""
    check_dir = target_dir.rstrip("/") + "/" + sub_dir + "/" if sub_dir else target_dir
    # 新剧目录可能还不存在（接口返回字符串错误）→ 当空目录处理，推送时 subDir 会自动建目录。
    # 只有「推完仍然读不到任何文件」才判为异常，停止后续批次，避免盲推。
    have, _, _ = nums_in(check_dir, strict=False)
    todo = [(m, n) for m, n in zip(mids, names)
            if (lambda s: s is not None and s not in have)(_suffix(n))]
    if log:
        log("推送：已有 %d，缺 %d" % (len(have), len(todo)))
    for i in range(0, len(todo), 20):
        sub = todo[i:i + 20]
        want = {_suffix(n) for _, n in sub}
        push([m for m, _ in sub], target_dir, sub_dir)
        have2 = set()
        for _ in range(rounds):
            time.sleep(wait)
            have2, _, _ = nums_in(check_dir)
            if want <= have2:
                break
        if have2 == set() and not want <= have2:
            if log:
                log("  推送后目录仍读不到（%s），中止剩余批次" % check_dir[-40:])
            break
        if not (want <= have2):
            rest = [(m, n) for m, n in sub if _suffix(n) not in have2]
            if rest:
                if log:
                    log("  该批缺 %d 条，补推一次" % len(rest))
                push([m for m, _ in rest], target_dir, sub_dir)
                time.sleep(wait * 2)
    return nums_in(check_dir)


def _suffix(name):
    m = re.search(r"-(\d+)$", name or "")
    return int(m.group(1)) if m else None
