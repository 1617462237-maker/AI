#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
素材消耗监测（易投 AI 投放与素材消耗监控报表）

- 抓报表页：REPORT_DATA 内嵌 今日 / 昨日 / 前2~6日 的素材消耗 Top 榜
- 每日落快照 data/spend_monitor/snapshots/<YYYY-MM-DD>.json（同一天多次抓覆盖最新）
- 从文件名解析剧名：裂变 `剧名_素材ID_YYMMDD_序号`、端原生 `AI剪-剧名-SYY-YYMMDD-序号.mp4`
- 按剧聚合各日消耗，标记「新起量」剧，登记到 data/spend_monitor/drama_registry.json

用法：
  python scripts/spend_monitor.py                 # 抓今天 + 分析 + 更新登记表
  python scripts/spend_monitor.py --no-fetch      # 不联网，用本地已有快照重算
  python scripts/spend_monitor.py --min-spend 5   # 剧级单日消耗门槛（默认 5 美元）
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request

BASE = "https://adinte.ejcop.com/prod-api/open/html"
TPL = ("https://ad-international.obs.cn-east-3.myhuaweicloud.com"
       "/ad-reports/template/2/index.html")
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.environ.get("DRAMA_SPEND_STORE") or os.path.join(SKILL_DIR, "data")
SNAP_DIR = os.path.join(STORE, "snapshots")
REGISTRY = os.path.join(STORE, "drama_registry.json")

# 报表里 7 个素材榜 -> 相对今天的天数偏移
SECTIONS = [
    ("materials_top50", 0),
    ("materials_top50_yesterday", 1),
    ("materials_top50_d2", 2),
    ("materials_top50_d3", 3),
    ("materials_top50_d4", 4),
    ("materials_top50_d5", 5),
    ("materials_top50_d6", 6),
]

RE_AICUT = re.compile(r"^AI剪-(.+?)-SYY-(\d{6})-(\d+)(?:\.mp4)?$", re.I)
RE_FISSION = re.compile(r"^(.*)_(\d{5,})_(\d{6})_(\d+)(?:\.mp4)?$")

ES_CHARS = set("ñáéíóúü¿¡ÁÉÍÓÚÑÜ")
PT_CHARS = set("ãõçâêôàÃÕÇÂÊÔÀ")
ES_WORDS = {"el", "la", "los", "las", "del", "que", "mi", "tu", "su", "por",
            "para", "con", "una", "un", "y", "no", "se", "lo", "al", "es",
            "en", "sus", "pero", "como", "más"}
PT_WORDS = {"o", "a", "os", "as", "do", "da", "dos", "das", "não", "uma",
            "um", "com", "para", "por", "se", "é", "em", "ao", "mais"}


def guess_lang(name):
    """按剧名的字符与常用词特征粗判语种，只作参考，别当定论。"""
    low = (name or "").lower()
    toks = set(re.findall(r"[a-záéíóúüñãõçâêôà]+", low))
    es = len(toks & ES_WORDS)
    pt = len(toks & PT_WORDS)
    if set(name) & PT_CHARS and (pt >= 2 or any(c in low for c in "ãõç")):
        return "葡语?"
    if (set(name) & ES_CHARS) and (es >= 2 or any(c in low for c in "ñ¿¡")):
        return "西语?"
    if es >= 3:
        return "西语?"
    return "英语?"


def fetch(timeout=60):
    v = int(dt.datetime.now().timestamp() * 1000)
    target = TPL + "?v=" + str(v)
    url = BASE + "?url=" + urllib.parse.quote(target, safe="")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def parse_report(html):
    i = html.find("window.REPORT_DATA")
    if i < 0:
        raise RuntimeError("页面里没有 REPORT_DATA，接口结构可能变了")
    i = html.find("{", i)
    obj, _ = json.JSONDecoder().raw_decode(html[i:])
    return obj


def drama_of(name):
    """从素材文件名解析剧名，返回 (剧名, 格式)。"""
    n = (name or "").strip()
    m = RE_AICUT.match(n)
    if m:
        return m.group(1).strip(), "AI剪"
    m = RE_FISSION.match(n)
    if m:
        return m.group(1).strip(), "裂变"
    return n, "未解析"


def normalize(report):
    """把 7 个榜单拍平成统一行：{day, name, drama, fmt, video_id, spend, y_spend, upload_time}"""
    today = dt.date.fromisoformat(report["range"]["start"][:10])
    rows = []
    data = report.get("data") or {}
    for key, off in SECTIONS:
        day = (today - dt.timedelta(days=off)).isoformat()
        for r in (data.get(key) or []):
            drama, fmt = drama_of(r.get("name"))
            rows.append({
                "day": day,
                "name": r.get("name"),
                "drama": drama,
                "fmt": fmt,
                "video_id": r.get("video_id"),
                "spend": round(float(r.get("spend") or 0), 2),
                "y_spend": round(float(r.get("y_spend") or 0), 2),
                "upload_time": r.get("upload_time"),
            })
    return today, rows


def agg_by_drama(rows):
    """剧 -> {day: spend}，并汇总条数"""
    agg = {}
    for r in rows:
        d = agg.setdefault(r["drama"], {"days": {}, "videos": 0, "fmt": r["fmt"]})
        d["days"][r["day"]] = round(d["days"].get(r["day"], 0) + r["spend"], 2)
        d["videos"] += 1
    return agg


def save_snapshot(today, report, rows):
    os.makedirs(SNAP_DIR, exist_ok=True)
    path = os.path.join(SNAP_DIR, today.isoformat() + ".json")
    payload = {
        "generated_at": report.get("generated_at"),
        "range": report.get("range"),
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "summary": report.get("data", {}).get("summary"),
        "daily_7d": report.get("data", {}).get("daily_7d"),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    return path


def load_snapshots():
    out = {}
    if not os.path.isdir(SNAP_DIR):
        return out
    for fn in sorted(os.listdir(SNAP_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(SNAP_DIR, fn), encoding="utf-8") as f:
                out[fn[:-5]] = json.load(f)
        except Exception:
            continue
    return out


def load_registry():
    if os.path.exists(REGISTRY):
        with open(REGISTRY, encoding="utf-8") as f:
            return json.load(f)
    return {"note": "起量剧名登记表：以后新命名一律用这里的标准剧名", "dramas": {}}


def save_registry(reg):
    os.makedirs(STORE, exist_ok=True)
    with open(REGISTRY, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true", help="不联网，用本地快照重算")
    ap.add_argument("--min-spend", type=float, default=0.1,
                    help="剧级单日消耗门槛，达到就算起量（默认 0.1 美元，用户 2026-12-29 定）")
    ap.add_argument("--re-rise-min", type=float, default=1.0,
                    help="再起量的绝对消耗下限（默认 1 美元，防 0.01→0.1 这类噪声）")
    args = ap.parse_args()

    if not args.no_fetch:
        html = fetch()
        report = parse_report(html)
        today, rows = normalize(report)
        path = save_snapshot(today, report, rows)
        print(f"快照已存：{path}（数据生成时间 {report.get('generated_at')}）")
    else:
        snaps = load_snapshots()
        if not snaps:
            sys.exit("本地没有快照，去掉 --no-fetch 先抓一次")
        latest = max(snaps)
        snap = snaps[latest]
        today = dt.date.fromisoformat(latest)
        rows = snap["rows"]
        print(f"用本地快照：{latest}（数据生成时间 {snap.get('generated_at')}）")

    agg = agg_by_drama(rows)
    days = sorted({r["day"] for r in rows})
    print(f"\n窗口 {days[0]} ~ {days[-1]}，榜内素材 {len(rows)} 条 / {len(agg)} 部剧")
    print("\n剧级消耗（美元，按窗口合计降序）：")
    print(f"{'剧名':<62}{'合计':>8}  " + "  ".join(d[5:] for d in days))
    order = sorted(agg.items(), key=lambda kv: -sum(kv[1]["days"].values()))
    for name, info in order:
        total = sum(info["days"].values())
        per = "  ".join(f"{info['days'].get(d, 0):>5.2f}" for d in days)
        print(f"{name[:60]:<62}{total:>8.2f}  {per}")

    # 登记表更新：
    # 1) 补登记：窗口内所有达标剧，首次达标日 = 窗口内第一次 >= 门槛那天（首次运行可补齐历史）
    # 2) 日常追加：最近 2 天达标的单独标为「新起量」
    # 3) 再起量：已登记剧在最近 2 天中某天 >= 前一天 2 倍 且 >= --re-rise-min
    reg = load_registry()
    dramas = reg.setdefault("dramas", {})
    added, rising_recent, re_risen = [], [], []
    for name, info in order:
        dd = info["days"]
        peak_day = max(dd, key=dd.get)
        peak = dd[peak_day]
        first_hit = next((d for d in days if dd.get(d, 0) >= args.min_spend), None)
        if not first_hit:
            continue
        is_new = name not in dramas
        is_recent = first_hit in days[-2:]
        if is_recent:
            rising_recent.append({
                "drama": name, "fmt": info["fmt"], "first_day": first_hit,
                "first_spend": dd[first_hit], "peak_day": peak_day, "peak": peak,
                "total": round(sum(dd.values()), 2), "videos": info["videos"],
            })
        if not is_new and not is_recent:
            # 再起量：早已起量的剧，只看完整的「昨天 vs 前天」，今天数据不完整不作数
            if len(days) >= 3:
                d, prevd = days[-2], days[-3]
                cur, prev = dd.get(d, 0), dd.get(prevd, 0)
                if cur >= args.re_rise_min and prev > 0 and cur >= prev * 2:
                    re_risen.append({"drama": name, "day": d, "cur": cur,
                                     "prev": prev, "prev_day": prevd})
        lang = guess_lang(name)
        if is_new:
            dramas[name] = {
                "drama": name,
                "fmt": info["fmt"],
                "lang_guess": lang,
                "first_rise_day": first_hit,
                "first_rise_spend": dd[first_hit],
                "peak_day": peak_day,
                "peak_spend": peak,
                "cum_spend_in_window": round(sum(dd.values()), 2),
                "videos": info["videos"],
                "source": "spend_monitor",
                "registered_at": dt.date.today().isoformat(),
                "last_seen_day": today.isoformat(),
            }
            added.append(name)
        else:
            e = dramas[name]
            e.setdefault("lang_guess", lang)
            e["last_seen_day"] = today.isoformat()
            e["peak_day"] = peak_day
            e["peak_spend"] = max(e.get("peak_spend", 0), peak)
            e["cum_spend_in_window"] = round(sum(dd.values()), 2)

    def _fmt_row(r, mark="★", extra=""):
        return (f"  {mark} {r['drama']}  [{r['fmt']}/{guess_lang(r['drama'])}]  "
                f"峰值 ${r['peak']:.2f}({r['peak_day']}) / 窗口累计 ${r['total']:.2f} "
                f"/ {r['videos']} 条{extra}")

    print(f"\n【新起量】最近 2 天（{days[-2]} / {days[-1]}）首次达标 >= ${args.min_spend:g}：")
    if rising_recent:
        for r in sorted(rising_recent, key=lambda x: -x["peak"]):
            print(_fmt_row(r, extra=f" / 首日 {r['first_day']} ${r['first_spend']:.2f}"))
    else:
        print("  （无）")

    print(f"\n【再起量】已登记剧最近 2 天较前一日翻倍且 >= ${args.re_rise_min:g}：")
    if re_risen:
        for r in sorted(re_risen, key=lambda x: -x["cur"]):
            print(f"  ↑ {r['drama']}  {r['day']}  ${r['cur']:.2f}（前一日 {r['prev_day']} ${r['prev']:.2f}，"
                  f"{r['cur'] / r['prev']:.1f} 倍）")
    else:
        print("  （无）")

    save_registry(reg)

    # 同步一份人可读的 CSV 清单，按峰值消耗降序
    import csv
    csv_path = os.path.join(STORE, "剧名登记表.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["剧名", "格式", "语种(粗判)", "首次起量日", "首次起量消耗$", "峰值日",
                    "峰值消耗$", "窗口累计$", "素材条数", "最近出现", "登记时间"])
        for e in sorted(dramas.values(),
                        key=lambda x: -float(x.get("peak_spend") or 0)):
            w.writerow([e.get(k, "") for k in (
                "drama", "fmt", "lang_guess", "first_rise_day", "first_rise_spend",
                "peak_day", "peak_spend", "cum_spend_in_window", "videos",
                "last_seen_day", "registered_at")])

    print(f"\n登记表 {REGISTRY}")
    print(f"CSV 清单 {csv_path}")
    print(f"  本次新增 {len(added)} 部：" + ("、".join(added) if added else "无"))
    print(f"  登记表累计 {len(dramas)} 部剧")


if __name__ == "__main__":
    main()
