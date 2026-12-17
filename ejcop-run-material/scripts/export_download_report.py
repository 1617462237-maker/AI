#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把当天从易投下载的素材数据导出成 CSV（消耗 / 上传人 / 分辨率 / 时长 / 码率 / fps / SAR / 大小）。

数据来源：<下载素材>/manifest_*.json（run_material.py --manifest 生成）。
文件定位：清单里记的目录找不到时按文件名在下载目录里兜底找（跨天窗口同名会被归到后一天目录）。

用法:
  python export_download_report.py "C:/苏月圆/0海外/WorkBuddy视频复刻/261217/裂变/下载素材"
  python export_download_report.py <下载素材目录> --out <输出.csv>
无参时按日期默认（可 --date YYMMDD 指定）：<base>/<YYMMDD>/裂变/下载素材
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_BASE = "C:/苏月圆/0海外/WorkBuddy视频复刻"
COLS = ["清单日", "实际位置", "文件", "上传人", "消耗金额", "消耗按天", "宽", "高",
        "时长秒", "MB", "码率kbps", "fps", "SAR"]


def probe(path: Path) -> dict:
    """ffprobe 取分辨率 / 帧率 / SAR / 时长 / 码率；失败返回空字段。"""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,avg_frame_rate,sample_aspect_ratio",
             "-show_entries", "format=duration,bit_rate", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        j = json.loads(r.stdout or "{}")
        s = (j.get("streams") or [{}])[0]
        f = j.get("format") or {}
        try:
            a, b = str(s.get("avg_frame_rate", "")).split("/")
            fps = round(int(a) / int(b), 2) if int(b) else ""
        except Exception:  # noqa: BLE001
            fps = ""
        return dict(宽=s.get("width", ""), 高=s.get("height", ""),
                    时长秒=round(float(f.get("duration", 0) or 0), 1),
                    MB=round(path.stat().st_size / 1048576, 1),
                    码率kbps=round(int(f.get("bit_rate", 0) or 0) / 1000),
                    fps=fps, SAR=s.get("sample_aspect_ratio") or "1:1")
    except Exception:  # noqa: BLE001
        return dict(宽="", 高="", 时长秒="", MB="", 码率kbps="", fps="", SAR="")


def build(dl_dir: Path) -> tuple[list[dict], list[tuple], list[Path]]:
    manifests = sorted(dl_dir.glob("manifest_*.json"))
    if not manifests:
        raise SystemExit(f"[错误] 没有清单：{dl_dir}/manifest_*.json")

    by_name: dict[str, Path] = {}
    for p in sorted(dl_dir.rglob("*.mp4")):
        by_name.setdefault(p.name, p)

    rows, missing = [], []
    seen: set[str] = set()
    for mf in manifests:
        d = json.loads(mf.read_text(encoding="utf-8"))
        for it in d.get("items") or []:
            name = it.get("file") or ""
            if not name:
                continue
            p = dl_dir / str(it.get("dir", "")) / name
            if not p.exists():
                p = by_name.get(name)
            if p is None or not p.exists():
                missing.append((it.get("dir"), name, it.get("spend")))
                continue
            seen.add(str(p.resolve()))
            rows.append(dict(清单日=it.get("dir", ""),
                             实际位置=os.path.relpath(p.parent, dl_dir).replace("\\", "/"),
                             文件=name,
                             上传人=it.get("uploadUser", ""),
                             消耗金额=it.get("spend", ""),
                             消耗按天=";".join(f"{k}={v}" for k, v in (it.get("days") or {}).items()),
                             **probe(p)))
    # 磁盘上有、清单里没有的文件（异常兜底，也要露出来）
    extra = [p for p in by_name.values() if str(p.resolve()) not in seen]
    for p in extra:
        rows.append(dict(清单日="(无清单记录)",
                         实际位置=os.path.relpath(p.parent, dl_dir).replace("\\", "/"),
                         文件=p.name, 上传人="", 消耗金额="", 消耗按天="", **probe(p)))

    rows.sort(key=lambda r: (str(r["清单日"]), -float(r["消耗金额"] or 0)))
    return rows, missing, extra


def write_csv(rows: list[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)


def summarize(rows: list[dict], missing, extra) -> None:
    spend = sum(float(r["消耗金额"] or 0) for r in rows)
    mb = sum(float(r["MB"] or 0) for r in rows)
    print(f"[下载数据] {len(rows)} 条  合计消耗 {spend:,.2f}  合计 {mb:.1f} MB")
    print("  按清单日:", dict(collections.Counter(r["清单日"] for r in rows)))
    print("  分辨率:", dict(collections.Counter(f'{r["宽"]}x{r["高"]}' for r in rows)))
    dur = [float(r["时长秒"]) for r in rows if r["时长秒"] != ""]
    if dur:
        print(f"  时长: {min(dur):.1f}s ~ {max(dur):.1f}s")
    print("  上传人:", dict(sorted(collections.Counter(r["上传人"] for r in rows).items(),
                                  key=lambda kv: -kv[1])))
    bad_sar = [r["文件"] for r in rows if str(r["SAR"]) not in ("1:1", "None", "")]
    if bad_sar:
        print(f"  [注意] SAR 非 1:1：{len(bad_sar)} 条 -> {bad_sar[:5]}")
    if missing:
        print(f"  [警告] 清单有记录但文件缺失 {len(missing)} 条：", file=sys.stderr)
        for m in missing:
            print(f"    {m}", file=sys.stderr)
    if extra:
        print(f"  [提示] 磁盘有但无清单记录 {len(extra)} 条（已按空消耗入表）")


def main() -> int:
    ap = argparse.ArgumentParser(description="导出当天下载素材数据 CSV")
    ap.add_argument("dl_dir", nargs="?", help="下载素材目录（含 manifest_*.json）")
    ap.add_argument("--date", default=None, help="日期 YYMMDD，配合默认目录用，默认今天")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--out", default=None, help="输出 CSV 路径，默认 <下载素材目录>/下载视频数据_<YYMMDD>.csv")
    args = ap.parse_args()

    if args.dl_dir:
        dl_dir = Path(args.dl_dir)
        tag = args.date or dt.date.today().strftime("%y%m%d")
    else:
        d = dt.date.today() if not args.date else dt.datetime.strptime(args.date, "%y%m%d").date()
        tag = d.strftime("%y%m%d")
        dl_dir = Path(args.base) / tag / "裂变" / "下载素材"

    if not dl_dir.exists():
        print(f"[跳过] 下载素材目录不存在：{dl_dir}")
        return 0

    rows, missing, extra = build(dl_dir)
    out = Path(args.out) if args.out else dl_dir / f"下载视频数据_{tag}.csv"
    write_csv(rows, out)
    summarize(rows, missing, extra)
    print(f"  CSV: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
