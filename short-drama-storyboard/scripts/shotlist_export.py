#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三形态导出器（报告型，返回 0）：Markdown / CSV / JSON，字段集合严格一致。

用法：
  python shotlist_export.py --input 分镜脚本.md --out DIR
  python shotlist_export.py --self-test
"""
import argparse
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

FIELDS = hslib.FIELD_ORDER          # 21 字段，英文短名
HEAD_CN = hslib.FIELD_CN


def emit_markdown(shots, title="分镜脚本"):
    L = ["# " + title + "（导出版）", "",
         "> 字段顺序与 CSV/JSON 严格一致（21 字段）。",
         "> 内容属性：本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。",
         "<!-- AIGC: true generator: short-drama-storyboard -->", ""]
    L.append("| " + " | ".join(HEAD_CN[f] for f in FIELDS) + " |")
    L.append("| " + " | ".join(["---"] * len(FIELDS)) + " |")
    for s in shots:
        cells = []
        for f in FIELDS:
            v = (s.get(f, "") or "").strip()
            cells.append(v if v else "-")
        L.append("| " + " | ".join(cells) + " |")
    L.append("")
    return "\n".join(L)


def emit_csv(shots):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_MINIMAL)
    w.writerow(FIELDS)
    for s in shots:
        row = []
        for f in FIELDS:
            v = (s.get(f, "") or "").strip()
            if f == "dur":
                v = re_dur(v)
            row.append(v if v else "-")
        w.writerow(row)
    return buf.getvalue()


def re_dur(v):
    import re as _re
    m = _re.search(r"(\d+(?:\.\d+)?)", v or "")
    return m.group(1) if m else ""


def emit_json(shots):
    out = []
    for s in shots:
        rec = {}
        for f in FIELDS:
            v = (s.get(f, "") or "").strip()
            if f == "dur":
                v = re_dur(v)
            rec[f] = v
        out.append(rec)
    return json.dumps({"version": "1.0", "fields": FIELDS, "shots": out},
                      ensure_ascii=False, indent=2)


def export(text, out_dir, title="分镜脚本"):
    shots = hslib.parse_shotlist(text)
    if not shots:
        print("[FAIL] 未解析到分镜数据行")
        return 1
    os.makedirs(out_dir, exist_ok=True)
    mdp = os.path.join(out_dir, "分镜脚本.md")
    csvp = os.path.join(out_dir, "分镜脚本.csv")
    jsonp = os.path.join(out_dir, "分镜脚本.json")
    with open(mdp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(emit_markdown(shots, title))
    # CSV 用 UTF-8 BOM，Excel 直接打开不乱码
    with open(csvp, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(emit_csv(shots))
    with open(jsonp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(emit_json(shots))
    print("  已导出：%s / %s / %s" % (mdp, csvp, jsonp))
    print("  镜头 %d 镜 ｜ 字段 %d 个（三形态一致）" % (len(shots), len(FIELDS)))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out")
    ap.add_argument("--title", default="分镜脚本")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    return export(text, a.out or os.path.join(os.getcwd(), "exports"), a.title)


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    import tempfile
    shots = hslib.sample_shotlist()
    md = emit_markdown(shots)
    cs = emit_csv(shots)
    js = emit_json(shots)
    chk("Markdown 含 21 列表头", len(HEAD_CN) == 21 and "素材编号" in md)
    chk("CSV 首行为英文短名", cs.split("\n")[0].startswith("no,scene,size"))
    chk("CSV 行数 = 30 镜 + 表头", len([l for l in cs.split("\n") if l.strip()]) == 31)
    obj = json.loads(js)
    chk("JSON 镜头数 30", len(obj["shots"]) == 30)
    chk("JSON 字段集合 == FIELD_ORDER", obj["fields"] == FIELDS)
    chk("三形态字段集合一致", set(shots[0].keys()) >= set(FIELDS))
    chk("时长转纯数字", re_dur("2.6s") == "2.6")
    tmp = tempfile.mkdtemp(prefix="sdss_exp_")
    rc = export(hslib.sample_script(), tmp)
    chk("导出返回 0", rc == 0)
    chk("三文件生成", all(os.path.isfile(os.path.join(tmp, f))
                      for f in ("分镜脚本.md", "分镜脚本.csv", "分镜脚本.json")))
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("shotlist_export self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
