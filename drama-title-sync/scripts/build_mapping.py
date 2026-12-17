#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从飞书「每日新剧剧目（海外新表格）」的 ndjson 记录生成剧名映射。

用法:
  python build_mapping.py --records records.ndjson --root "<裂变导出目录>" \
      --date-tag=-261217-SYY --out mapping.json

只读：不碰磁盘上的视频文件，只产出 mapping.json 供 apply_mapping.py 用。
"""
import argparse
import json
import re
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
LEAD = re.compile(r"[0-9０-９%％.．、]")
ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
SKIP_DIRS = {"国内", "国外"}
SEPS = ("—", " - ", ", ", "，", " – ")


def split_title(name: str):
    """拆成 (英文段, 中文段)。中文段从第一个汉字起，并把紧邻的数字（如 280斤）算进中文段。"""
    m = CJK.search(name)
    if not m:
        return name.strip(), ""
    start = m.start()
    while start > 0 and LEAD.match(name[start - 1]):
        start -= 1
    return name[:start].strip(" -—,，"), name[start:].strip()


def norm(s: str) -> str:
    s = (s or "").lower()
    return re.sub(r"[\s\-—_,，。.!！?？'\"·:：;；]", "", s)


def clean(s: str) -> str:
    s = ILLEGAL.sub("", s)
    return re.sub(r"\s{2,}", " ", s).strip(" -—")


def shorten(en: str, limit: int, fallback: str = "") -> str:
    """英文超长时压成第一主句；再不行就用原文件夹里的英文段。"""
    if len(en) <= limit:
        return en
    heads = []
    for sep in SEPS:
        if sep in en:
            head = en.split(sep)[0].strip()
            if len(head) >= 10:
                heads.append(head)
    heads = [h for h in heads if len(h) <= max(limit, len(fallback))]
    if fallback and 10 <= len(fallback) <= limit:
        heads.append(fallback)
    if heads:
        return min(heads, key=len)
    # 没有分隔符：按词边界硬切到 limit
    words, out = en.split(), ""
    for w in words:
        if len(out) + len(w) + 1 > limit and out:
            break
        out = (out + " " + w).strip()
    return out or en


def load_records(path: Path):
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def match(folder: str, rows):
    """返回 (record, score, status)。score: 3=中文全等 2=中文包含/英文命中 0=无。"""
    en, zh = split_title(folder)
    ne, nz = norm(en), norm(zh)
    best, best_score = None, 0
    for r in rows:
        zh_f = norm(str(r.get("中文剧名") or ""))
        en_f = norm(str(r.get("改名后") or ""))
        or_f = norm(str(r.get("原剧名") or ""))
        score = 0
        if nz and zh_f and len(zh_f) >= 4:
            if nz == zh_f:
                score = 3
            elif (nz in zh_f or zh_f in nz) and min(len(nz), len(zh_f)) >= 5:
                score = 2
        if score < 3 and ne and len(ne) >= 6:
            for cand in (en_f, or_f):
                if cand and len(cand) >= 6 and (ne == cand or ne in cand or cand in ne):
                    score = 2
                    break
        if score > best_score:
            best, best_score = r, score
    if best_score == 3:
        return best, 3, "已匹配(高)"
    if best_score == 2:
        return best, 2, "已匹配(需复核)"
    return None, 0, "未匹配"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True, help="lark-cli base +record-list 导出的 ndjson")
    ap.add_argument("--root", required=True, help="裂变导出目录")
    ap.add_argument("--date-tag", required=True, help="文件名里的日期段，如 -261217-SYY（写成 --date-tag=-261217-SYY）")
    ap.add_argument("--out", default="mapping.json")
    ap.add_argument("--en-limit", type=int, default=40, help="英文段超过这个长度自动压短")
    args = ap.parse_args()

    rows = load_records(Path(args.records))
    root = Path(args.root)
    dirs = sorted(
        [d for d in root.iterdir() if d.is_dir() and d.name not in SKIP_DIRS],
        key=lambda d: d.name.lower(),
    )

    items = []
    for d in dirs:
        rec, score, status = match(d.name, rows)
        en0, zh0 = split_title(d.name)
        if rec:
            zh = (rec.get("中文剧名") or "").strip() or zh0
            en_src = (rec.get("改名后") or "").strip() or en0
        else:
            zh, en_src = zh0, en0
        en = shorten(en_src, args.en_limit, fallback=en0)
        items.append({
            "old": d.name,
            "new": clean(en + zh),
            "en": en,
            "zh": zh,
            "source_en": en_src,
            "改名后": (rec or {}).get("改名后"),
            "原剧名": (rec or {}).get("原剧名"),
            "中文剧名": (rec or {}).get("中文剧名"),
            "record_id": (rec or {}).get("record_id"),
            "语种": (rec or {}).get("语种"),
            "status": status,
            "note": "" if en == en_src else f"英文 {len(en_src)} 字 -> {len(en)} 字（{en}）",
        })

    payload = {"date_tag": args.date_tag, "root": str(root), "items": items}
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"目录 {len(items)} 个 -> {args.out}")
    for it in items:
        flag = "OK " if it["status"] == "已匹配(高)" else "!! "
        print(f"{flag}{it['old']}\n    -> {it['new']}  [{it['status']}] {it['note']}")


if __name__ == "__main__":
    main()
