# -*- coding: utf-8 -*-
"""
飞书多维表格「每日新剧剧目（海外新表格）」同步

把飞书记录拉成本地缓存 data/drama-tracker/feishu.json，供 pipeline 打「已上飞书」标记。
依赖 lark-cli（已授权 user 身份）。

用法:
  python sync_feishu.py --workdir <工作区绝对路径>
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys

BASE_TOKEN = "AEyqbPw70aJgyEsTpk4cKRjYnqI"
TABLE_ID = "tblhPG0s5zFKmBgS"
BASE_URL = "https://ojizm3hsnd.feishu.cn/wiki/ZG5wwqZeyioegrke5WbcznVKnEe?sheet=hDZ6Yt"

F_CN = "fldJU99fTc"      # 中文剧名
F_ORIG = "fldcRd0qLP"    # 原剧名
F_RENAME = "fldGyE7tRc"  # 改名后
F_DATE = "fld38vs8OA"    # 预估发布时间
F_UPLOAD = "fldLbf7Wvo"  # 上传时间（自动更新）
F_LANG = "fldJvX1tE2"    # 语种
F_JTYPE = "fld5EihbIj"   # 剧目类型
F_TYPE = "fldElmqFzm"    # 类型
F_GROUP = "fldZVsXhSs"   # 小组

FIELDS = [F_CN, F_ORIG, F_RENAME, F_DATE, F_UPLOAD, F_LANG, F_JTYPE, F_TYPE, F_GROUP]


def one(v):
    """select 字段取首值"""
    if isinstance(v, list):
        return "、".join(str(x) for x in v if x)
    return v or ""


def day(v):
    """日期字段取 YYYY-MM-DD"""
    if not v:
        return ""
    s = str(v)
    return s[:10]


def cli_bin():
    """Windows 上 lark-cli 是 .cmd（子进程不能直接跑无扩展名的 sh 脚本）"""
    import shutil
    for name in ("lark-cli.cmd", "lark-cli.exe", "lark-cli"):
        p = shutil.which(name)
        if p:
            return p
    return None


def fetch(workdir):
    exe = cli_bin()
    if not exe:
        sys.exit("[feishu] 找不到 lark-cli，先确认已安装并授权")
    rel = "./data/drama-tracker/_fspage.ndjson"
    page_file = os.path.join(workdir, "data", "drama-tracker", "_fspage.ndjson")
    rows, offset = [], 0
    while True:
        cmd = [exe, "base", "+record-list",
               "--base-token", BASE_TOKEN, "--table-id", TABLE_ID]
        for f in FIELDS:
            cmd += ["--field-id", f]
        cmd += ["--limit", "2000", "--offset", str(offset),
                "--format", "ndjson", "--output", rel, "--overwrite", "--as", "user"]
        try:
            raw = subprocess.check_output(cmd, cwd=workdir, text=True, stderr=subprocess.PIPE)
        except FileNotFoundError:
            sys.exit("[feishu] 找不到 lark-cli，先确认已安装并授权")
        except subprocess.CalledProcessError as e:
            sys.exit("[feishu] 拉取失败: %s" % (e.stderr or e.output or "")[:500])
        info = json.loads(raw or "{}")
        if info.get("ok") is False:
            sys.exit("[feishu] 拉取失败: %s" % (raw or "")[:500])
        # 带 --output 时 stdout 是 manifest（records_count/has_more），不是标准信封
        data = info.get("data") or info
        if not os.path.isfile(page_file):
            break
        page = [json.loads(l) for l in open(page_file, encoding="utf-8") if l.strip()]
        rows += page
        if not data.get("has_more") or not page:
            break
        offset += len(page)
        if offset > 40000:
            break
    for f in (page_file, page_file.replace(".ndjson", ".manifest.json")):
        if os.path.isfile(f):
            os.remove(f)
    return rows


def build(workdir):
    rows = fetch(workdir)
    items, seen = [], set()
    for r in rows:
        cn = (r.get("中文剧名") or "").strip()
        orig = (r.get("原剧名") or "").strip()
        rename = (r.get("改名后") or "").strip()
        if rename in ("-", "—", ""):
            rename = ""
        d = day(r.get("预估发布时间"))
        up = str(r.get("上传时间（自动更新）") or "").strip()
        if not (cn or orig or rename):
            continue
        rid = r.get("record_id") or ""
        key = rid or (cn + "|" + orig + "|" + d)
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "rid": rid, "cn": cn, "orig": orig, "rename": rename,
            "d": d, "up": up,
            "lang": one(r.get("语种")), "jtype": one(r.get("剧目类型")),
            "type": one(r.get("类型")), "group": one(r.get("小组")),
        })
    items.sort(key=lambda x: (x["d"], x["cn"]), reverse=True)
    out = {
        "source": "飞书 · 漫剧分销每日剧目 · 每日新剧剧目（海外新表格）",
        "url": BASE_URL,
        "fetchedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(items),
        "items": items,
    }
    p = os.path.join(workdir, "data", "drama-tracker", "feishu.json")
    tmp = p + ".tmp"
    json.dump(out, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    print("[feishu] %d 条记录 → %s" % (len(items), p))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", default=os.getcwd())
    a = ap.parse_args()
    build(os.path.abspath(a.workdir))


if __name__ == "__main__":
    main()
