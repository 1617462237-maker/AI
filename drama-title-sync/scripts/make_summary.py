#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 mapping.json + 实际目录生成剧名汇总表（xlsx）。

用法:
  python make_summary.py --root "<裂变导出目录>" --mapping mapping.json \
      --out "261217裂变素材名称汇总.xlsx"

三个 sheet：剧名汇总 / 中英文清单 / 全部视频文件。
行顺序按文件夹名排序；语言取飞书「语种」，缺失时留空。
需要 openpyxl：pip install openpyxl
"""
import argparse
import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

LANG_MAP = {"西语": "西班牙语", "英语": "英语", "印尼语": "印尼语", "中文": "中文", "泰语": "泰语", "葡语": "葡萄牙语"}


def lang_of(item):
    raw = item.get("语种") or ""
    if isinstance(raw, list):
        raw = "、".join(str(x) for x in raw)
    parts = [p.strip() for p in str(raw).replace("、", ",").split(",") if p.strip()]
    return "、".join(LANG_MAP.get(p, p) for p in parts) or "—"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--mapping", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    root = Path(args.root)
    data = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    tag = data["date_tag"]

    rows, detail = [], []
    for i, it in enumerate(sorted(data["items"], key=lambda x: x["new"].lower()), 1):
        d = root / it["new"]
        fs = sorted(d.rglob("*.mp4")) if d.is_dir() else []
        dom = sum(1 for f in fs if f.stem.endswith("-国内"))
        abr = sum(1 for f in fs if f.stem.endswith("-国外"))
        rows.append((i, it["en"], it["zh"], lang_of(it), len(fs), dom, abr, it["old"], it["status"]))
        for f in fs:
            stem, i_tag = f.stem, f.stem.find(tag)
            method = no = region = ""
            if i_tag > 0:
                left, right = stem[:i_tag], stem[i_tag:]
                left = left.split("-", 1)[1] if left.startswith("视频裂变衍生-") else left
                method = left.split("-", 1)[0]
                bits = right[len(tag):].strip("-").split("-")
                no = bits[0] if bits else ""
            region = "国内" if stem.endswith("-国内") else ("国外" if stem.endswith("-国外") else "")
            detail.append((it["new"], f.name, method, no, region))

    wb = Workbook()
    ws = wb.active
    ws.title = "剧名汇总"
    head_fill = PatternFill("solid", fgColor="1F4E78")
    head_font = Font(bold=True, color="FFFFFF", size=11)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers = ["序号", "英文 / 原名", "中文名", "语言", "视频数", "国内", "国外", "原文件夹名", "匹配"]
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = head_fill, head_font, border
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for r in rows:
        ws.append(list(r))
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=ws.max_row, column=c)
            cell.border = border
            cell.alignment = Alignment(vertical="center", wrap_text=(c in (2, 3, 8)))
    for i, w in enumerate([6, 46, 26, 12, 8, 8, 8, 52, 14], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

    ws2 = wb.create_sheet("中英文清单")
    ws2.append(["英文 / 原名", "中文名"])
    for c in (1, 2):
        cell = ws2.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = head_fill, head_font, border
        cell.alignment = Alignment(horizontal="center")
    for _, en, zh, *_ in rows:
        ws2.append([en, zh])
        for c in (1, 2):
            cell = ws2.cell(row=ws2.max_row, column=c)
            cell.border = border
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws2.column_dimensions["A"].width = 46
    ws2.column_dimensions["B"].width = 26
    ws2.freeze_panes = "A2"

    ws3 = wb.create_sheet("全部视频文件")
    ws3.append(["所属剧名", "文件名", "手法", "序号", "地区"])
    for c in range(1, 6):
        cell = ws3.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = head_fill, head_font, border
        cell.alignment = Alignment(horizontal="center")
    for row in detail:
        ws3.append(list(row))
        for c in range(1, 6):
            cell = ws3.cell(row=ws3.max_row, column=c)
            cell.border = border
            cell.alignment = Alignment(vertical="center")
    for i, w in enumerate([50, 80, 20, 8, 8], 1):
        ws3.column_dimensions[get_column_letter(i)].width = w
    ws3.freeze_panes = "A2"

    wb.save(args.out)
    print(f"saved {args.out} | 剧名 {len(rows)} | 视频 {len(detail)}")


if __name__ == "__main__":
    main()
