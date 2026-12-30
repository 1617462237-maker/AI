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
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.environ.get("DRAMA_SPEND_STORE") or os.path.join(SKILL_DIR, "data")
SNAP_DIR = os.path.join(STORE, "snapshots")
REGISTRY = os.path.join(STORE, "drama_registry.json")

OBS = "https://ad-international.obs.cn-east-3.myhuaweicloud.com/ad-reports/template/"

# 两份报表（2026-12-30 用户最终定：template/1 = 原片，template/2 = 剪辑素材）
# 注意：内部代号 fission/raw 是历史遗留，与中文标签的对应关系以 URL 为准：
#   raw     = template/1 = 原片报表     -> 备注「原片$X」
#   fission = template/2 = 剪辑素材报表 -> 备注「（剪辑素材）$Y」
SOURCES = {
    "fission": {"tpl": OBS + "2/index.html", "label": "剪辑素材", "prefix": "s"},
    "raw": {"tpl": OBS + "1/index.html", "label": "原片", "prefix": "r"},
}

# 报表里 7 个榜单 -> 相对今天的天数偏移（两份报表同名同结构）
SECTIONS = [
    ("materials_top50", 0),
    ("materials_top50_yesterday", 1),
    ("materials_top50_d2", 2),
    ("materials_top50_d3", 3),
    ("materials_top50_d4", 4),
    ("materials_top50_d5", 5),
    ("materials_top50_d6", 6),
]
PLAYLET_SECTIONS = [
    ("playlets_d0", 0),
    ("playlets_d1", 1),
    ("playlets_d2", 2),
    ("playlets_d3", 3),
    ("playlets_d4", 4),
    ("playlets_d5", 5),
    ("playlets_d6", 6),
]

RE_AICUT = re.compile(r"^AI剪-(.+?)-SYY-(\d{6})-(\d+)(?:\.mp4)?$", re.I)
RE_FISSION = re.compile(r"^(.*)_(\d{5,})_(\d{6})_(\d+)(?:\.mp4)?$")
# 原片-<中英混名>-HCC-<YYMMDD>[-国内/国外]-<序号>.mp4
RE_RAWFILE = re.compile(r"^原片-(.+?)-(HCC|SYY|BS)(?:-(\d{6}))?(?:-(国内|国外))?-(\d+)(?:\.mp4)?$", re.I)
# 切片-<剧名>_BS-<序号>.mp4（下划线连接，跟原片/AI剪不同）
RE_SLICE = re.compile(r"^切片-(.+?)_(HCC|SYY|BS)-(\d+)(?:\.mp4)?$", re.I)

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


def fetch(tpl, timeout=60):
    v = int(dt.datetime.now().timestamp() * 1000)
    target = tpl + ("&" if "?" in tpl else "?") + "v=" + str(v)
    url = BASE + "?url=" + urllib.parse.quote(target, safe="")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_source(key):
    """抓单份报表，返回 (report, today, rows, players)。"""
    html = fetch(SOURCES[key]["tpl"])
    report = parse_report(html)
    today, rows, players = normalize(report, key)
    return report, today, rows, players


def parse_report(html):
    i = html.find("window.REPORT_DATA")
    if i < 0:
        raise RuntimeError("页面里没有 REPORT_DATA，接口结构可能变了")
    i = html.find("{", i)
    obj, _ = json.JSONDecoder().raw_decode(html[i:])
    return obj


def drama_of(name):
    """从素材文件名解析剧名，返回 (剧名, 格式)。

    「原片-…-HCC-…」是原始片文件名，解析出来中英混写（中文名+英文名），
    统一走 canonical() 收敛成标准剧名，别把它当剧名登记。
    """
    n = (name or "").strip()
    m = RE_AICUT.match(n)
    if m:
        return canonical(m.group(1).strip()), "AI剪"
    m = RE_RAWFILE.match(n)
    if m:
        return canonical(m.group(1).strip()), "原片"
    m = RE_SLICE.match(n)
    if m:
        return canonical(m.group(1).strip()), "切片"
    m = RE_FISSION.match(n)
    if m:
        return canonical(m.group(1).strip()), "裂变"
    return canonical(n), "未解析"


def canon_key(name):
    """剧名归一化后的判重键：去空白/标点（含全角逗号、冒号、结尾句点），全小写。"""
    s = (name or "").lower()
    for ch in " \u3000\t'’‘\":：.。,，、;；!！?？—–-_()（）[]【】&":
        s = s.replace(ch, "")
    return s


def canonical(name):
    """把同一部剧的多种写法收敛：按 canon_key 建索引，取「信息最全」的那条写法。

    典型：`The CEO's Secret Twins` / `The CEOs Secret Twins` 是同一部；
    `原片-The Billionaire Wife's Vengeance-领主前妻的终极复仇` 这种中英混写的，
    取冒号/空格分隔后最长的英文段。规则保持保守，只做规则明确的重写。
    """
    n = (name or "").strip()
    if not n:
        return n
    # 中英混写：优先取「英文主体」，中文段留给飞书表里的中文剧名列
    if re.search(r"[\u4e00-\u9fff]", n) and re.search(r"[A-Za-z]{3}", n):
        # 把连续中文段整体挖掉，剩下的英文主体按长度取最长的
        eng = re.sub(r"[\u4e00-\u9fff]+", " ", n)
        parts = [p.strip() for p in re.split(r"[-_—–|]+", eng) if re.search(r"[A-Za-z]{3}", p)]
        if parts:
            return max(parts, key=len).strip()
    return n


def normalize(report, source="fission"):
    """把 7 个榜单拍平成统一行 + 短剧级行。

    rows:    {day, name, drama, fmt, video_id, spend, y_spend, upload_time, source, acct}
             —— 素材榜，剧名从文件名解析（裂变）/ 直接用短剧名（端原生报表的素材榜）
    players: {day, drama, cn, spend, acct_id, acct_name, source}
             —— 短剧级（只有报告 A 有），剧名直接来自 playlet_name
    """
    today = dt.date.fromisoformat(report["range"]["start"][:10])
    rows, players = [], []
    data = report.get("data") or {}

    for key, off in SECTIONS:
        day = (today - dt.timedelta(days=off)).isoformat()
        for r in (data.get(key) or []):
            name = r.get("name")
            drama, fmt = drama_of(name)
            # uploader 是上传人（人名），不是投放账号，别写进「消耗账号」
            rows.append({
                "day": day,
                "name": name,
                "drama": drama,
                "fmt": fmt,
                "video_id": r.get("video_id"),
                "spend": round(float(r.get("spend") or 0), 2),
                "y_spend": round(float(r.get("y_spend") or 0), 2),
                "upload_time": r.get("upload_time"),
                "source": source,
                "acct": "",
            })

    for key, off in PLAYLET_SECTIONS:
        day = (today - dt.timedelta(days=off)).isoformat()
        for r in (data.get(key) or []):
            nm = (r.get("playlet_name") or "").strip()
            if not nm:
                continue
            players.append({
                "day": day,
                "drama": nm,
                "cn": (r.get("playlet_zh_name") or "").strip(),
                "spend": round(float(r.get("spend") or 0), 2),
                "acct_id": str(r.get("advertiser_id") or "").strip(),
                "acct_name": (r.get("advertiser_name") or "").strip(),
                "source": source,
            })
    return today, rows, players


def acct_label(acct_id, acct_name):
    """账号列写法：账号名 + 空格 + id（用户 2026-12-30 定）。"""
    bits = [x for x in (acct_name or "", acct_id or "") if x]
    return " ".join(bits)


def pick_account(per_acct):
    """多账号时只填消耗最高的那个。per_acct: {(id,name): spend}"""
    if not per_acct:
        return None, 0.0
    (aid, anm), sp = max(per_acct.items(), key=lambda kv: kv[1])
    return acct_label(aid, anm), sp


def agg_by_drama(rows, players=None):
    """剧 -> {days:{day:spend}, videos, fmt, source, raw_days, acct:{day:{acct:spend}}, drama}

    同一部剧可能同时出现在素材榜和短剧级榜里，会重复计数。
    规则（2026-12-30）：**同一天若短剧级榜有该剧，以短剧级为准**（官方按剧聚合，更准），
    只有短剧级榜没覆盖到的日子才用素材榜累计。source 标 "raw" 表示这天是短剧级数据。
    聚合键用 canon_key()，同一剧的不同写法（带不带冒号/撇号）算一部。
    """
    agg = {}

    def slot(raw_name, fmt, default_source):
        key = canon_key(raw_name)
        d = agg.get(key)
        nm = canonical(raw_name)
        if d is None:
            d = agg[key] = {"drama": nm, "days": {}, "videos": 0, "fmt": fmt,
                            "source": default_source, "raw_days": set(), "acct": {},
                            "fis": {}, "rpl": {}}   # 按源分记：fis=template/2剪辑素材, rpl=template/1原片
        elif len(nm) > len(d["drama"]):
            d["drama"] = nm          # 取信息更全的那条写法
        return d

    # 第一步：素材榜（按源分记：fission=template/2剪辑素材，raw=template/1原片）
    for r in rows:
        d = slot(r["drama"], r["fmt"], r.get("source", "fission"))
        d["days"][r["day"]] = round(d["days"].get(r["day"], 0) + r["spend"], 2)
        bucket = d["rpl" if r.get("source") == "raw" else "fis"]
        bucket[r["day"]] = round(bucket.get(r["day"], 0) + r["spend"], 2)
        d["videos"] += 1
    # 第二步：短剧级榜覆盖同一天（覆盖当天的素材榜数字）
    for p in (players or []):
        d = slot(p["drama"], "端原生", "raw")
        if p["day"] not in d["raw_days"]:
            d["days"][p["day"]] = 0.0
            d["raw_days"].add(p["day"])
        d["days"][p["day"]] = round(d["days"][p["day"]] + p["spend"], 2)
        d["rpl"][p["day"]] = round(d["rpl"].get(p["day"], 0) + p["spend"], 2)
        d["source"] = "raw"
        a = d["acct"].setdefault(p["day"], {})
        k = (p["acct_id"], p["acct_name"])
        a[k] = round(a.get(k, 0) + p["spend"], 2)
    for d in agg.values():
        d.pop("raw_days", None)
    return agg


def save_snapshot(today, report, rows, players=None, source="fission"):
    os.makedirs(SNAP_DIR, exist_ok=True)
    path = os.path.join(SNAP_DIR, today.isoformat() + ".json")
    payload = {
        "source": source,
        "generated_at": report.get("generated_at"),
        "range": report.get("range"),
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "playlets": players or [],
        "summary": report.get("data", {}).get("summary"),
        "daily_7d": report.get("data", {}).get("daily_7d"),
    }
    # 两份报表写同一份日期快照的对应段，互不覆盖
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            # 老格式顶层 rows/summary 等是旧的，迁到子段后清掉，别留两份数据互相干扰
            for k in ("rows", "playlets", "summary", "daily_7d", "generated_at", "range", "fetched_at"):
                old.pop(k, None)
            old[source] = payload
            old.setdefault("source_group", {})[source] = payload.get("generated_at")
            payload = old
        except Exception:
            pass
    else:
        payload = {source: payload, "source_group": {source: payload.get("generated_at")}}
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


def load_latest():
    """取最新快照里两份报表的 rows / playlets。兼容老格式（顶层就是 fission 段）。"""
    snaps = sorted(f for f in os.listdir(SNAP_DIR) if f.endswith(".json"))
    if not snaps:
        return None, [], []
    with open(os.path.join(SNAP_DIR, snaps[-1]), encoding="utf-8") as f:
        snap = json.load(f)
    if "rows" in snap:          # 老格式，只有裂变
        return dt.date.fromisoformat(snaps[-1][:-5]), snap["rows"], []
    day = dt.date.fromisoformat(snaps[-1][:-5])
    rows, players = [], []
    # 短剧级榜只用 raw 那份：fission 报表里也有 playlets，但跟素材榜是同一批数据的重复维度，
    # 两份都收会让「首次达标日」被别的写法带偏，只认 raw。
    for key in ("fission", "raw"):
        seg = snap.get(key) or {}
        rows += seg.get("rows") or []
    players = (snap.get("raw") or {}).get("playlets") or []
    return day, rows, players


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true", help="不联网，用本地快照重算")
    ap.add_argument("--min-spend", type=float, default=0.1,
                    help="剧级单日消耗门槛，达到就算起量（默认 0.1 美元，用户 2026-12-29 定）")
    ap.add_argument("--re-rise-min", type=float, default=1.0,
                    help="再起量的绝对消耗下限（默认 1 美元，防 0.01→0.1 这类噪声）")
    ap.add_argument("--sources", default="fission,raw",
                    help="要抓哪几份报表，逗号分隔：fission / raw，默认两份都抓")
    args = ap.parse_args()

    if not args.no_fetch:
        keys = [k.strip() for k in args.sources.split(",") if k.strip()]
        today, rows, players = None, [], []
        for k in keys:
            if k not in SOURCES:
                sys.exit("未知数据源 %s，可选 %s" % (k, "/".join(SOURCES)))
            rep, t, r_, p_ = fetch_source(k)
            path = save_snapshot(t, rep, r_, p_, k)
            print(f"快照已存：{path} [{SOURCES[k]['label']}]（数据生成时间 {rep.get('generated_at')}）")
            today = t
            rows += r_
            if k == "raw":      # 短剧级榜只认 raw 报表，fission 的 playlets 与素材榜重复
                players += p_
    else:
        today, rows, players = load_latest()
        if today is None:
            sys.exit("本地没有快照，去掉 --no-fetch 先抓一次")
        print(f"用本地快照：{today}")

    agg = agg_by_drama(rows, players)
    days = sorted({d for info in agg.values() for d in info["days"]})
    print(f"\n窗口 {days[0]} ~ {days[-1]}，素材/短剧行 {len(rows)}+{len(players)} 条 / {len(agg)} 部剧")
    print("\n剧级消耗（美元，按窗口合计降序；raw=template/1原片）：")
    print(f"{'剧名':<58}{'源':>5}{'合计':>9}  " + "  ".join(d[5:] for d in days))
    order = sorted(agg.items(), key=lambda kv: -sum(kv[1]["days"].values()))
    for name, info in order:
        total = sum(info["days"].values())
        per = "  ".join(f"{info['days'].get(d, 0):>5.2f}" for d in days)
        print(f"{name[:56]:<58}{info.get('source', 'fission')[:4]:>5}{total:>9.2f}  {per}")

    # 登记表更新：
    # 1) 补登记：窗口内所有达标剧，首次达标日 = 窗口内第一次 >= 门槛那天（首次运行可补齐历史）
    # 2) 日常追加：最近 2 天达标的单独标为「新起量」
    # 3) 再起量：已登记剧在最近 2 天中某天 >= 前一天 2 倍 且 >= --re-rise-min
    reg = load_registry()
    dramas = reg.setdefault("dramas", {})
    # 登记表按 canon_key 建索引，同一部剧换个写法（冒号/撇号）不会重复登记
    reg_idx = {canon_key(e.get("drama")): k for k, e in dramas.items()}
    added, rising_recent, re_risen = [], [], []
    for key, info in order:
        name = info["drama"]
        dd = info["days"]
        peak_day = max(dd, key=dd.get)
        peak = dd[peak_day]
        first_hit = next((d for d in days if dd.get(d, 0) >= args.min_spend), None)
        if not first_hit:
            continue
        is_new = key not in reg_idx
        is_recent = first_hit in days[-2:]
        acct_day = info.get("acct", {}).get(first_hit) or info.get("acct", {}).get(peak_day) or {}
        acct, acct_spend = pick_account(acct_day)
        if is_recent:
            rising_recent.append({
                "drama": name, "fmt": info["fmt"], "first_day": first_hit,
                "first_spend": dd[first_hit], "peak_day": peak_day, "peak": peak,
                "total": round(sum(dd.values()), 2), "videos": info["videos"],
                "source": info.get("source", "fission"), "acct": acct,
                "acct_spend": acct_spend, "n_acct": len(acct_day),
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
            base = name
            reg_key, n = base, 2
            while reg_key in dramas:      # 不同写法的同名剧，别覆盖已有条目
                reg_key = "%s #%d" % (base, n)
                n += 1
            dramas[reg_key] = {
                "drama": name,
                "fmt": info["fmt"],
                "lang_guess": lang,
                "first_rise_day": first_hit,
                "first_rise_spend": dd[first_hit],
                "peak_day": peak_day,
                "peak_spend": peak,
                "cum_spend_in_window": round(sum(dd.values()), 2),
                "videos": info["videos"],
                "source": info.get("source", "spend_monitor"),
                "acct": acct,
                "acct_spend": acct_spend,
                "registered_at": dt.date.today().isoformat(),
                "last_seen_day": today.isoformat(),
            }
            reg_idx[key] = reg_key
            added.append(name)
        else:
            e = dramas[reg_idx[key]]
            e.setdefault("lang_guess", lang)
            e.setdefault("source", info.get("source", "spend_monitor"))
            e["last_seen_day"] = today.isoformat()
            e["peak_day"] = peak_day
            e["peak_spend"] = max(e.get("peak_spend", 0), peak)
            e["cum_spend_in_window"] = round(sum(dd.values()), 2)
            if acct:
                e["acct"] = acct
                e["acct_spend"] = acct_spend

    def _fmt_row(r, mark="★", extra=""):
        src = "原片" if r.get("source") == "raw" else "剪辑素材"
        ac = (" / 账号 %s $%.2f" % (r["acct"], r["acct_spend"])) if r.get("acct") else ""
        more = ("（共 %d 个账号，取最高）" % r["n_acct"]) if (r.get("n_acct") or 0) > 1 else ""
        return (f"  {mark} {r['drama']}  [{src}/{guess_lang(r['drama'])}]  "
                f"峰值 ${r['peak']:.2f}({r['peak_day']}) / 窗口累计 ${r['total']:.2f} "
                f"/ {r['videos']} 条{ac}{more}{extra}")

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
        w.writerow(["剧名", "来源", "格式", "语种(粗判)", "首次起量日", "首次起量消耗$", "峰值日",
                    "峰值消耗$", "窗口累计$", "素材条数", "消耗账号", "账号消耗$",
                    "最近出现", "登记时间"])
        for e in sorted(dramas.values(),
                        key=lambda x: -float(x.get("peak_spend") or 0)):
            w.writerow([e.get(k, "") for k in (
                "drama", "source", "fmt", "lang_guess", "first_rise_day", "first_rise_spend",
                "peak_day", "peak_spend", "cum_spend_in_window", "videos", "acct", "acct_spend",
                "last_seen_day", "registered_at")])

    print(f"\n登记表 {REGISTRY}")
    print(f"CSV 清单 {csv_path}")
    print(f"  本次新增 {len(added)} 部：" + ("、".join(added) if added else "无"))
    print(f"  登记表累计 {len(dramas)} 部剧")


if __name__ == "__main__":
    main()
