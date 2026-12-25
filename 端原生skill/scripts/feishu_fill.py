# -*- coding: utf-8 -*-
"""飞书「每日端原生剧目」三列回填 —— 端原生skill 专用。

三列：易投素材库目录（全路径）/ 剪辑人员=月圆 / 是否完成剪辑=是
坑：剧名带 `&` 时用 `cmd /c lark-cli.cmd` 会被 cmd 截断 → 必须用 node 直调 run.js。
"""
import json, re, subprocess, unicodedata

NODE = r"C:/Users/HP/.workbuddy/binaries/node/versions/22.23.4-6/node.exe"
RUNJS = r"C:/Users/HP/.workbuddy/binaries/node/cli-connector-packages/node_modules/@larksuite/cli/scripts/run.js"
BASE = "AEyqbPw70aJgyEsTpk4cKRjYnqI"
TBL = "tblBgTEzArMeAFQY"
CWD = r"C:/Users/HP/WorkBuddy/spaces/2026_12_10_11-49-23/work/端原生261222"


def lark(args, timeout=180):
    try:
        r = subprocess.run([NODE, RUNJS] + args, capture_output=True, text=True, timeout=timeout, cwd=CWD)
        return json.loads(r.stdout)
    except Exception:
        return {}


def dump_records(script="dump_feishu.py", cwd=CWD, timeout=300):
    """跑 dump_feishu.py 导出 feishu_map.json（字段：record_id/原剧名/易投素材库目录/剪辑人员/是否完成剪辑）"""
    try:
        subprocess.run([r"C:/Users/HP/.workbuddy/binaries/python/envs/default/Scripts/python.exe", script],
                       capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except Exception:
        pass
    try:
        return json.load(open(cwd + "/feishu_map.json", encoding="utf-8"))
    except Exception:
        return []


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower().replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff\u0e00-\u0e7f]+", " ", s)
    return re.sub(r" +", " ", s).strip()


def find_record(title, records):
    """按「原剧名」匹配；平台剧名常有全角/空格差异，做包含匹配兜底"""
    key = norm(title)
    for r in records:
        if norm(r.get("原剧名") or "") == key:
            return r.get("record_id")
    cands = [r for r in records if key and key in norm(r.get("原剧名") or "")]
    if len(cands) == 1:
        return cands[0].get("record_id")
    for r in records:
        k = norm(r.get("原剧名") or "")
        if k and k in key:
            return r.get("record_id")
    return None


def fill(record_id, dir_path, records=None):
    payload = {"update_records": {record_id: {
        "易投素材库目录": dir_path, "剪辑人员": ["月圆"], "是否完成剪辑": ["是"]}}}
    return lark(["base", "+record-batch-update", "--base-token", BASE, "--table-id", TBL,
                 "--json", json.dumps(payload, ensure_ascii=False), "--as", "user", "--format", "json"])


def read_back(record_id):
    return lark(["base", "+record-get", "--base-token", BASE, "--table-id", TBL,
                 "--record-id", record_id, "--as", "user", "--format", "json"])
