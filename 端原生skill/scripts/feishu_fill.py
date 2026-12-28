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


def is_recut(r):
    return "重新剪辑" in (r.get("备注") or "")


def find_record(title, records, recut=False):
    """按「原剧名」匹配。**同一剧名可能有两行**：原始行 + 备注=重新剪辑 的新行。
    recut=True 只认「备注 含 重新剪辑」的行；recut=False 只认没有该备注的行 —— 绝不互相覆盖。
    2026-12-28 修：重剪行常用**截短剧名**（如 My Husband Divorced Me 99），精确匹配到原行后
    必须继续并入包含匹配，否则 recut 行永远找不到、飞书漏填。"""
    key = norm(title)
    exact = [r for r in records if norm(r.get("原剧名") or "") == key]
    contain = [r for r in records if key and key in norm(r.get("原剧名") or "")] + \
              [r for r in records if norm(r.get("原剧名") or "") and norm(r.get("原剧名") or "") in key]
    pool = exact + [r for r in contain if r not in exact]
    if not pool:
        return None
    want = [r for r in pool if is_recut(r)] if recut else [r for r in pool if not is_recut(r)]
    if len(want) >= 1:
        return want[0].get("record_id")
    return None


LANG_CN = {"en": "英语", "es": "西语", "pt": "葡语", "th": "泰语", "id": "印尼语", "ja": "日语", "zh": "中文"}


def language_of(title, records, lang=None):
    """取该剧的「语言」值：优先复制同剧**原始行**（非重剪行）的语言；取不到再用语种代码映射。
    2026-12-28 用户定：重新剪辑的特殊任务必须把「语言」填上（表里是单选，选项：英语/印尼语/泰语/葡语/西语/日语/中文）。"""
    key = norm(title)
    pool = [r for r in records if norm(r.get("原剧名") or "") == key] or \
           [r for r in records if key and key in norm(r.get("原剧名") or "")] or \
           [r for r in records if norm(r.get("原剧名") or "") and norm(r.get("原剧名") or "") in key]
    for r in pool:
        if is_recut(r):
            continue
        v = r.get("语言")
        if isinstance(v, list) and v:
            return str(v[0])
        if isinstance(v, str) and v.strip():
            return v.strip()
    return LANG_CN.get(lang or "", "")


def fill(record_id, dir_path, records=None, language=None):
    rec = {"易投素材库目录": dir_path, "剪辑人员": ["月圆"], "是否完成剪辑": ["是"]}
    if language:
        rec["语言"] = language          # 单选字段，直接传值（传数组会被平台拒）
    payload = {"update_records": {record_id: rec}}
    return lark(["base", "+record-batch-update", "--base-token", BASE, "--table-id", TBL,
                 "--json", json.dumps(payload, ensure_ascii=False), "--as", "user", "--format", "json"])


def read_back(record_id):
    return lark(["base", "+record-get", "--base-token", BASE, "--table-id", TBL,
                 "--record-id", record_id, "--as", "user", "--format", "json"])
