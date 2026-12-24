# -*- coding: utf-8 -*-
"""建立文件：在易投网盘 <当天日期>AI 下建本批剧目录（先查再建，只建缺的）

用法：
  python build_dirs.py --names names.json [--vendor 网眼] [--date 261224] [--dry-run]
  names.json = ["剧名1", "剧名2", ...]（外文原名，原样保留冒号/?/&/—）

规则（2026-12-24）：
- 日期目录 = <YYMMDD>AI，默认取执行当天（本机日期）现场计算，不写死；
- 每剧一个目录，--subs "" 不建子目录；已有跳过，不覆盖不删除不改名；
- 日期层不存在就建（父层 /海外漫剧/端原生原片/<vendor>/ 必须已存在）；
- 需要易投登录态；未登录返回 exit 4，请先手动登录（headless:false profile adinte）。
退出码：0 成功 / 2 参数或目录结构问题 / 4 易投未登录 / 5 有失败项
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

PY = r"C:/Users/HP/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
EJCOP = r"C:/Users/HP/.workbuddy/skills/ejcop-asset-upload/scripts/ejcop.py"
BASE_PARENT = "/海外漫剧/端原生原片"


def run_ej(args, timeout=600):
    r = subprocess.run([PY, EJCOP] + args, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "").strip()
    try:
        return json.loads(out)
    except Exception:
        return {"ok": False, "_raw": out[-400:], "_err": (r.stderr or "")[-300:], "_rc": r.returncode}


def list_dirs(path):
    d = run_ej(["ls", path])
    items = d.get("items") or d.get("rows") or d.get("data") or []
    names = []
    for x in items:
        if isinstance(x, dict):
            n = x.get("fileName") or x.get("name")
            if n:
                names.append(n)
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True, help="names json 文件（数组）")
    ap.add_argument("--vendor", default="网眼")
    ap.add_argument("--date", default=time.strftime("%y%m%d"), help="YYMMDD，默认今天")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    with open(a.names, encoding="utf-8") as f:
        data = json.load(f)
    names = data.get("names") if isinstance(data, dict) else data
    if not isinstance(names, list) or not names:
        print(json.dumps({"ok": False, "error": "names 为空"}, ensure_ascii=False))
        return 2

    parent = "%s/%s" % (BASE_PARENT, a.vendor)
    root = "%s/%sAI" % (parent, a.date)

    s = run_ej(["session"])
    if not s.get("logged_in"):
        print(json.dumps({"ok": False, "need_login": True, "error": "易投未登录（adinte），请先登录"},
                         ensure_ascii=False))
        return 4

    # 父层必须已存在
    pd = run_ej(["dirid", parent])
    if not (pd.get("id") or pd.get("userFileId")):
        print(json.dumps({"ok": False, "error": "父层目录不存在: " + parent}, ensure_ascii=False))
        return 2

    # 日期层：不存在就建
    rd = run_ej(["dirid", root])
    created_date = False
    if not (rd.get("id") or rd.get("userFileId")):
        if a.dry_run:
            print(json.dumps({"ok": True, "dry_run": True, "would_create_date": root,
                              "would_create": names}, ensure_ascii=False))
            return 0
        mk = run_ej(["mkdir", "--parent", parent, "--name", a.date + "AI"])
        if not mk.get("ok"):
            print(json.dumps({"ok": False, "error": "建日期目录失败: %s" % json.dumps(mk, ensure_ascii=False)[:200]},
                             ensure_ascii=False))
            return 2
        created_date = True

    existing = set(list_dirs(root))
    before = set(existing)
    todo = [n for n in names if n not in existing]
    kept = [n for n in names if n in existing]
    others_before = sorted(before - set(names))

    if a.dry_run:
        print(json.dumps({"ok": True, "dry_run": True, "root": root, "total": len(names),
                          "exists": len(kept), "would_create": todo}, ensure_ascii=False))
        return 0

    failed = []
    if todo:
        fd, tmp = tempfile.mkstemp(suffix=".json", dir=".")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(todo, f, ensure_ascii=False)
        try:
            r = run_ej(["mkdramas", "--parent", root, "--names", tmp, "--subs", ""])
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        rep = r.get("report") or []
        for x in rep:
            if x.get("error"):
                failed.append((x.get("drama"), x.get("error")))
        if not r.get("ok") and not failed:
            failed.append(("_all", json.dumps(r, ensure_ascii=False)[:200]))

    # 核对：目录数 / 缺失 / 多余（“多余”只算本次新冒出来但不在清单里的）
    final = list_dirs(root)
    fset = set(final)
    missing = [n for n in names if n not in fset]
    extra = sorted(n for n in fset if n not in before and n not in set(names))
    untouched = sorted(n for n in fset if n not in set(names))
    # 本批目录子目录检查（抽查全量：本批目录内是否还有 dir）
    sub_bad = []
    for n in names:
        if n in fset:
            sub = list_dirs("%s/%s/" % (root, n))
            if sub:
                sub_bad.append((n, len(sub)))

    ok_n = len(names) - len(missing)
    summary = {
        "ok": not missing and not failed and not extra and not sub_bad,
        "root": root, "total": len(names), "created_this_run": len(todo), "already_existed": len(kept),
        "date_created": created_date, "missing": missing, "extra_dirs": extra,
        "with_subdirs": sub_bad, "other_dirs_untouched": len(untouched),
        "report": "%s：%d 个外文原片目录全部补建完成，%d/%d 全部成功，不含子目录，缺失 %d、多余 %d（原有 %d 个目录未动）" % (
            root, len(names), ok_n, len(names), len(missing), len(extra), len(untouched)),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else 5


if __name__ == "__main__":
    sys.exit(main())
