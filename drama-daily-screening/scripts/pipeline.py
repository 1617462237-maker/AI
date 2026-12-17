# -*- coding: utf-8 -*-
"""
漫剧爆量追踪 pipeline
  1) 拉取看板 data.js
  2) 在指定时刻做筛选（起算差 / 24h / 48h）
  3) 落盘当日快照（同一天多次跑以最后一次为准，幂等）
  4) 清掉 60 天前的快照
  5) 生成自包含 HTML 看板

用法:
  python pipeline.py run                 # 拉数据 + 筛选 + 出网页（每日主流程）
  python pipeline.py run --no-fetch      # 用本地缓存 data.js
  python pipeline.py backfill            # 用 tsList 历史快照回填历史
  python pipeline.py build               # 只重建网页
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ_OFFSET = 8 * 3600


# ----------------------------------------------------------------------------- 配置
def load_config(workdir):
    cfg = {
        "board": "https://drama-growth-board.app.workbuddy.host",
        "sharecode": "S25Z7ELZSD",
        "retentionDays": 60,
        "d24": 100.0,   # 万
        "d48": 150.0,   # 万
        "gapA": 5.0,
        "gapB": 6.0,
        "gapC": 8.0,
        "workdir": workdir,
    }
    p = os.path.join(SKILL_DIR, "config.json")
    if os.path.isfile(p):
        cfg.update(json.load(open(p, encoding="utf-8")))
    cfg["workdir"] = workdir
    cfg["store"] = os.path.join(workdir, "data", "drama-tracker")
    cfg["snaps"] = os.path.join(cfg["store"], "snaps")
    cfg["cache"] = os.path.join(cfg["store"], "data.js")
    cfg["html"] = os.path.join(workdir, "漫剧爆量追踪.html")
    os.makedirs(cfg["snaps"], exist_ok=True)
    return cfg


# ----------------------------------------------------------------------------- 工具
def ts2dt(t):
    return dt.datetime.utcfromtimestamp(t + TZ_OFFSET)


def ts2label(t, fmt="%m-%d %H:%M"):
    return ts2dt(t).strftime(fmt)


def val_at(ts_list, ser, target):
    """在 target 时刻用相邻非空快照线性插值；越界返回 None"""
    pts = [(ts_list[i], ser[i]) for i in range(len(ser)) if ser[i] is not None]
    if len(pts) < 2 or target < pts[0][0]:
        return None
    if target >= pts[-1][0]:
        return pts[-1][1]
    for i in range(1, len(pts)):
        t0, v0 = pts[i - 1]
        t1, v1 = pts[i]
        if t1 >= target:
            return v1 if t1 == t0 else v0 + (v1 - v0) * (target - t0) / (t1 - t0)
    return None


# ----------------------------------------------------------------------------- 语种
LANG_ORDER = [
    "英语", "西语", "葡语", "印尼语", "泰语", "日语", "韩语", "越南语", "阿语",
    "土耳其语", "法语", "德语", "意大利语", "俄语", "印地语", "马来语", "菲律宾语",
    "波兰语", "荷兰语", "希伯来语", "希腊语", "中文",
]
LANG_ALIAS = {
    "英语": "英语", "英文": "英语", "美语": "英语", "美式英语": "英语",
    "西语": "西语", "西班牙语": "西语", "拉美西语": "西语", "墨西哥西语": "西语",
    "葡语": "葡语", "葡萄牙语": "葡语", "巴西葡语": "葡语",
    "印尼语": "印尼语", "印度尼西亚语": "印尼语", "马来语": "马来语",
    "日语": "日语", "日文": "日语", "韩语": "韩语", "韩文": "韩语", "朝鲜语": "韩语",
    "泰语": "泰语", "阿语": "阿语", "阿拉伯语": "阿语",
    "法语": "法语", "德语": "德语", "越南语": "越南语", "越语": "越南语",
    "土耳其语": "土耳其语", "俄语": "俄语", "印地语": "印地语", "印度语": "印地语",
    "菲律宾语": "菲律宾语", "他加禄语": "菲律宾语", "意大利语": "意大利语",
    "波兰语": "波兰语", "荷兰语": "荷兰语", "希伯来语": "希伯来语", "希腊语": "希腊语",
    "中文": "中文", "国语": "中文", "普通话": "中文",
}
CN_LANG_RE = re.compile("(" + "|".join(sorted(LANG_ALIAS, key=len, reverse=True)) + ")")

# 文字体系直接判语种（非拉丁）
SCRIPT_RANGES = [
    ((0x0E00, 0x0E7F), "泰语"),
    ((0x3040, 0x30FF), "日语"),
    ((0xAC00, 0xD7AF), "韩语"), ((0x1100, 0x11FF), "韩语"), ((0x3130, 0x318F), "韩语"),
    ((0x0600, 0x06FF), "阿语"), ((0x0750, 0x077F), "阿语"),
    ((0xFB50, 0xFDFF), "阿语"), ((0xFE70, 0xFEFF), "阿语"),
    ((0x0400, 0x04FF), "俄语"),
    ((0x0900, 0x097F), "印地语"),
    ((0x0590, 0x05FF), "希伯来语"),
    ((0x0370, 0x03FF), "希腊语"),
]
VI_CH = set("ạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹđ")
PT_CH = set("ãõ")
ES_CH = set("ñ¿¡")
TR_CH = set("ığşİĞŞ")
PL_CH = set("ąćęłńśźż")
# 拉丁语言只认「高辨识度词」，且至少命中 2 个，避免英语标题误判
HINT_W = [
    ("葡语", {"não", "você", "filha", "mãe", "irmã", "irmão", "coração", "noiva",
             "noivo", "divórcio", "viúva", "rainha", "herança", "dinheiro", "segredo",
             "casamento", "bilionário", "fortuna"}),
    ("西语", {"venganza", "heredera", "heredero", "prometida", "suegra", "abuela",
             "millonario", "millonaria", "traicionada", "humilló", "dinero", "boda",
             "hermano", "hermana", "nieta", "nieto", "divorcio", "viuda", "renace",
             "oculta", "gorda", "juré", "volví", "suegro"}),
    ("印尼语", {"aku", "kamu", "tidak", "yang", "dengan", "cinta", "suami", "istri",
              "anak", "kini", "jadi", "juta", "miliar", "rahasia", "dendam",
              "pernikahan", "kekayaan", "pembalasan", "pewaris", "janda", "gadis",
              "dikhianati", "miskin"}),
    ("法语", {"une", "des", "pour", "avec", "amour", "mariage", "épouse", "époux",
             "héritière", "héritier", "bébé", "mère", "père", "fille", "fils", "reine",
             "roi", "mensonge", "richesse", "fiancée", "veuve", "tromperie"}),
    ("德语", {"liebe", "rache", "hochzeit", "geheimnis", "erbin", "scheidung",
             "reichtum", "königin", "könig", "tochter", "sohn", "mutter", "vater",
             "millionär", "ehe", "lüge"}),
    ("土耳其语", {"aşk", "intikam", "gizli", "milyoner", "evlilik", "servet", "yemin",
               "düğün", "boşanma", "miras", "zengin", "fakir", "kraliçe", "koca", "karı"}),
    ("意大利语", {"amore", "vendetta", "moglie", "marito", "segreto", "matrimonio",
               "figlia", "figlio", "milioniario", "erede", "regina", "povertà",
               "bugia", "sposata"}),
    ("荷兰语", {"liefde", "wraak", "geheim", "huwelijk", "vrouw", "dochter", "zoon",
              "miljonair", "erfgenaam", "koningin", "scheiding", "bedrog"}),
    ("菲律宾语", {"mga", "pag-ibig", "asawa", "milyonaryo", "paghihiganti", "mayaman",
               "mahirap", "sekretong"}),
]
HINT_MIN = 2


def script_lang(t):
    for (lo, hi), lang in SCRIPT_RANGES:
        if any(lo <= ord(c) <= hi for c in t):
            return lang
    return None


def guess_lang(nm, cn):
    """语种判定：cn 标记 > 文字体系 > 专属字符 > 高辨识词(≥2) > 兜底英语"""
    if cn:
        m = CN_LANG_RE.search(cn)
        if m:
            return LANG_ALIAS[m.group(1)]
    t = nm or ""
    if not t.strip():
        return "未标注"
    # 纯中文名 = 国产中文剧
    cjk = sum(1 for c in t if 0x4E00 <= ord(c) <= 0x9FFF)
    if cjk and cjk >= max(2, len(t.strip()) * 0.5):
        return "中文"
    lang = script_lang(t)
    if lang:
        return lang
    if any(c in VI_CH for c in t):
        return "越南语"
    if any(c in TR_CH for c in t):
        return "土耳其语"
    if any(c in PL_CH for c in t):
        return "波兰语"
    if "ß" in t:
        return "德语"
    if any(c in PT_CH for c in t):
        return "葡语"
    if any(c in ES_CH for c in t):
        return "西语"
    w = set(re.findall(r"[a-zà-ÿ]+", t.lower()))
    for lang, hs in HINT_W:
        if len(w & hs) >= HINT_MIN:
            return lang
    return "英语"


def short_cn(cn):
    if not cn:
        return ""
    m = re.search(r"AI-(.+?)-([\u4e00-\u9fa5]{1,6}语)-DS", cn)
    if m:
        s = re.sub(r"^([A-Z]+\d+-S\d+-)+", "", m.group(1))
        return s
    s = re.sub(r"^AIGC\d+-AI-", "", cn)
    return s


# ----------------------------------------------------------------------------- 飞书
def norm_title(s):
    """剧名归一：小写、去标点空格、去全角符号，只留字母数字与汉字"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (s or "").lower())


def feishu_variants(s):
    """一个剧名可能带分隔符/重复，拆出多个候选"""
    out = set()
    s = (s or "").strip()
    if not s:
        return out
    out.add(s)
    for part in re.split(r"[,，/、|｜]+", s):
        part = part.strip()
        if part and part not in ("-", "—"):
            out.add(part)
    return out


def load_feishu(cfg):
    """读飞书同步缓存；没有就返回空（页面显示未同步）"""
    p = os.path.join(cfg["store"], "feishu.json")
    if not os.path.isfile(p):
        return None
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        print("[warn] 飞书缓存读取失败: %s" % e)
        return None
    idx = {}
    for it in d.get("items", []):
        date = it.get("d") or ""
        if not date and it.get("up"):
            date = str(it["up"]).replace("/", "-")
        val = {"d": date, "rid": it.get("rid") or "",
               "up": it.get("up") or "", "lang": it.get("lang") or "",
               "jtype": it.get("jtype") or ""}
        for key in ("cn", "orig", "rename"):
            for v in feishu_variants(it.get(key)):
                k = norm_title(v)
                if len(k) >= 4 and k not in idx:
                    idx[k] = val
    d["_index"] = idx
    return d


def match_feishu(idx, rec):
    if not idx:
        return None
    for key in ("cn", "nm"):
        for v in feishu_variants(rec.get(key)):
            k = norm_title(v)
            if len(k) >= 4 and k in idx:
                return idx[k]
    return None


# ----------------------------------------------------------------------------- 筛选
def load_board(cfg, fetch=True):
    src = os.path.join(cfg["workdir"], "data", "drama-board", "data.js")
    if fetch or not os.path.isfile(src):
        url = "%s/data.js?sharecode=%s&t=%d" % (
            cfg["board"].rstrip("/"), cfg["sharecode"], int(dt.datetime.now().timestamp()))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8")
        os.makedirs(os.path.dirname(src), exist_ok=True)
        open(src, "w", encoding="utf-8").write(raw)
        print("[fetch] %d bytes" % len(raw))
    raw = open(src, encoding="utf-8").read()
    body = raw[raw.index("{"):].rstrip().rstrip(";")
    return json.loads(body)


def screen_at(D, at_ts, cfg):
    """在 at_ts 时刻做筛选，返回剧集列表（按 id 去重）"""
    ts_list = D["tsList"]
    scope_name = {x["k"]: x["t"] for x in D["scopes"]}
    d24_th = cfg["d24"] * 1e4
    d48_th = cfg["d48"] * 1e4
    best = {}
    for x in D["rows"]:
        ser = x.get("series") or []
        rp = x.get("realPub") or 0
        if not rp or not any(v for v in ser if v):
            continue
        gap = abs(rp - x["baseTs"]) / 86400.0
        if gap > cfg["gapC"]:
            continue
        vn = val_at(ts_list, ser, at_ts)
        v24 = val_at(ts_list, ser, at_ts - 86400)
        v48 = val_at(ts_list, ser, at_ts - 172800)
        if None in (vn, v24, v48):
            continue
        d24, d48 = vn - v24, vn - v48
        if d24 <= d24_th or d48 <= d48_th:
            continue
        tier = "A" if gap <= cfg["gapA"] else ("B" if gap <= cfg["gapB"] else "C")
        rec = {
            "id": x["id"], "nm": x["nm"], "cn": short_cn(x.get("cn")),
            "lang": guess_lang(x["nm"], x.get("cn")),
            "chan": x.get("chan") or "", "tags": x.get("tags") or "",
            "sc": scope_name.get(x["scope"], x["scope"]),
            "gap": round(gap, 1), "d24": round(d24), "d48": round(d48),
            "cum": round(x.get("d") or 0), "g": round((x.get("g") or 0) * 100, 1),
            "eps": x.get("eps"), "url": x.get("url") or "",
            "pub": ts2label(rp, "%Y-%m-%d"), "base": x.get("baseLabel") or "",
            "tier": tier,
        }
        k = rec["id"]
        if k not in best or rec["d48"] > best[k]["d48"]:
            best[k] = rec
    return sorted(best.values(), key=lambda r: -r["d48"])


# ----------------------------------------------------------------------------- 快照
def snap_file(cfg, date_str):
    return os.path.join(cfg["snaps"], date_str + ".json")


def save_snap(cfg, date_str, as_of, records):
    payload = {
        "date": date_str,
        "asOf": as_of,
        "asOfLabel": ts2label(as_of),
        "savedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "records": records,
    }
    p = snap_file(cfg, date_str)
    # 同一天多次跑：只在 asOf 更新（或相等）时覆盖，保留最新数据
    if os.path.isfile(p):
        old = json.load(open(p, encoding="utf-8"))
        if old.get("asOf", 0) > as_of:
            print("[snap] %s 已有更新快照(%s)，跳过" % (date_str, old.get("asOfLabel")))
            return old
    json.dump(payload, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[snap] %s → %d 部 (asOf %s)" % (date_str, len(records), payload["asOfLabel"]))
    return payload


def load_snaps(cfg):
    out = []
    for f in sorted(os.listdir(cfg["snaps"])):
        if not f.endswith(".json"):
            continue
        try:
            out.append(json.load(open(os.path.join(cfg["snaps"], f), encoding="utf-8")))
        except Exception as e:
            print("[warn] 读取失败 %s: %s" % (f, e))
    return out


def purge(cfg):
    keep_days = cfg["retentionDays"]
    cutoff = (dt.datetime.now() - dt.timedelta(days=keep_days)).date()
    removed = []
    for f in os.listdir(cfg["snaps"]):
        if not f.endswith(".json"):
            continue
        try:
            d = dt.date.fromisoformat(f[:-5])
        except ValueError:
            continue
        if d < cutoff:
            os.remove(os.path.join(cfg["snaps"], f))
            removed.append(f)
    if removed:
        print("[purge] 清除 %d 个超过 %d 天的快照: %s" % (len(removed), keep_days, ", ".join(removed)))


# ----------------------------------------------------------------------------- 汇总
def iso_week_key(d):
    y, w, _ = d.isocalendar()
    return "%d-W%02d" % (y, w)


def board_tag_universe(cfg):
    """大盘全部去重剧集的标签分布，用于算命中率；无缓存返回 {}"""
    p = os.path.join(cfg["workdir"], "data", "drama-board", "data.js")
    if not os.path.isfile(p):
        return {}
    try:
        raw = open(p, encoding="utf-8").read()
        D = json.loads(raw[raw.index("{"):].rstrip().rstrip(";"))
    except Exception:
        return {}
    seen, cnt = set(), {}
    for x in D["rows"]:
        if x["id"] in seen:
            continue
        seen.add(x["id"])
        for t in split_tags(x.get("tags")):
            cnt[t] = cnt.get(t, 0) + 1
    return {"total": len(seen), "tags": cnt}


def build_payload(cfg, snaps, board_meta=None):
    snaps = sorted(snaps, key=lambda s: s["date"])
    # 飞书标记：每次重建都按最新飞书缓存重算，不冻结在快照里
    fs = load_feishu(cfg)
    if fs:
        for s in snaps:
            for r in s["records"]:
                hit = match_feishu(fs["_index"], r)
                if hit:
                    r["fs"] = hit
                else:
                    r.pop("fs", None)
    # 首次入选日（按剧 id）
    first_seen = {}
    for s in snaps:
        for r in s["records"]:
            if r["id"] not in first_seen:
                first_seen[r["id"]] = (s["date"], r)

    days = []
    for s in snaps:
        days.append({"date": s["date"], "asOf": s["asOfLabel"], "count": len(s["records"]),
                     "records": s["records"]})

    daily, weekly, monthly = [], [], []
    for s in snaps:
        d = dt.date.fromisoformat(s["date"])
        new = [r for r in s["records"] if first_seen[r["id"]][0] == s["date"]]
        daily.append({
            "key": s["date"], "label": d.strftime("%m-%d"),
            "count": len(new), "inc48": sum(r["d48"] for r in new),
            "inc24": sum(r["d24"] for r in new),
            "tags": top_tags(new),
            "tiers": tier_count(new),
        })

    def agg(items, keyfn, labelfn):
        buckets = {}
        for it in items:
            d = dt.date.fromisoformat(it["key"])
            k = keyfn(d)
            b = buckets.setdefault(k, {"key": k, "label": labelfn(d),
                                       "count": 0, "inc48": 0, "inc24": 0})
            b["count"] += it["count"]
            b["inc48"] += it["inc48"]
            b["inc24"] += it["inc24"]
        return list(buckets.values())

    weekly = agg(daily, iso_week_key, lambda d: "%d-W%02d" % d.isocalendar()[:2])
    monthly = agg(daily, lambda d: d.strftime("%Y-%m"), lambda d: d.strftime("%Y-%m"))

    # 周期内题材 TOP3（按首次入选的剧）
    recs_by_period = {}
    for did, (date_str, rec) in first_seen.items():
        d = dt.date.fromisoformat(date_str)
        for k in (iso_week_key(d), d.strftime("%Y-%m")):
            recs_by_period.setdefault(k, []).append(rec)
    for b in weekly + monthly:
        rs = recs_by_period.get(b["key"], [])
        b["tags"] = top_tags(rs)
        b["tiers"] = tier_count(rs)

    total_recs = list(first_seen.values())
    all_recs = [r for _, r in total_recs]
    totals = {
        "n": len(first_seen),
        "inc48": sum(r["d48"] for _, r in total_recs),
        "inc24": sum(r["d24"] for _, r in total_recs),
        "tiers": tier_count(all_recs),
        "langs": counter_field(all_recs, "lang"),
        "chans": counter_field(all_recs, "chan"),
        "tags": counter_tags(all_recs),
        "days": len(snaps),
        "span": (snaps[0]["date"], snaps[-1]["date"]) if snaps else ("", ""),
    }
    # 标签全量汇总 + 命中率（该题材下入选剧数 / 大盘该题材剧数）
    uni = board_tag_universe(cfg)
    utags = uni.get("tags", {})
    tag_stats = []
    for tag, n in counter_tags(all_recs):
        sub = [r for r in all_recs if tag in split_tags(r.get("tags"))]
        base = utags.get(tag, 0)
        tag_stats.append({
            "t": tag, "n": n,
            "p": round(n / max(1, len(all_recs)) * 100, 1),
            "base": base,
            "hit": round(n / base * 100, 1) if base else None,
            "f": sum(1 for r in sub if r.get("chan") == "女频"),
            "m": sum(1 for r in sub if r.get("chan") == "男频"),
            "ex": [r["nm"] for r in sorted(sub, key=lambda x: -x["d48"])[:2]],
        })

    return {
        "thresholds": {"d24": cfg["d24"], "d48": cfg["d48"],
                       "gapA": cfg["gapA"], "gapB": cfg["gapB"], "gapC": cfg["gapC"]},
        "retentionDays": cfg["retentionDays"],
        "generatedAt": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "latest": days[-1] if days else None,
        "days": days, "daily": daily, "weekly": weekly, "monthly": monthly,
        "totals": totals, "tagStats": tag_stats,
        "langsKnown": LANG_ORDER,
        "feishu": {
            "synced": bool(fs),
            "fetchedAt": (fs or {}).get("fetchedAt", ""),
            "count": (fs or {}).get("count", 0),
            "source": (fs or {}).get("source", ""),
            "url": (fs or {}).get("url", ""),
            "matched": sum(1 for r in all_recs if r.get("fs")),
        },
        "tagUniverse": uni.get("total", 0),
        "board": board_meta or {},
    }


def split_tags(s):
    return [t.strip() for t in re.split(r"[、/]", s or "") if t.strip()]


def top_tags(recs, n=5):
    from collections import Counter
    c = Counter()
    for r in recs:
        for t in split_tags(r.get("tags")):
            c[t] += 1
    return c.most_common(n)


def tier_count(recs):
    c = {"A": 0, "B": 0, "C": 0}
    for r in recs:
        c[r["tier"]] = c.get(r["tier"], 0) + 1
    return c


def counter_field(recs, k):
    from collections import Counter
    return Counter(r.get(k) or "未标注" for r in recs).most_common()


def counter_tags(recs):
    from collections import Counter
    c = Counter()
    for r in recs:
        for t in split_tags(r.get("tags")):
            c[t] += 1
    return c.most_common()


# ----------------------------------------------------------------------------- 网页
def render(cfg, payload):
    tpl = open(os.path.join(SKILL_DIR, "assets", "template.html"), encoding="utf-8").read()
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    html = tpl.replace("__PAYLOAD__", data)
    html = html.replace("__GENERATED__", payload["generatedAt"])
    open(cfg["html"], "w", encoding="utf-8").write(html)
    print("[html] %s (%.0f KB)" % (cfg["html"], len(html) / 1024))


# ----------------------------------------------------------------------------- 主流程
def cmd_run(cfg, fetch=True):
    D = load_board(cfg, fetch=fetch)
    at = D["curTs"]
    recs = screen_at(D, at, cfg)
    # 快照以"数据日期"归档（而非运行日期）：看板未更新时重复跑不会产生空记录
    data_date = ts2dt(at).strftime("%Y-%m-%d")
    meta = {"built": D.get("built"), "curLabel": D.get("curLabel"),
            "curTs": at, "tdBase": D.get("tdBase"), "tdHours": D.get("tdHours")}
    save_snap(cfg, data_date, at, recs)
    purge(cfg)
    payload = build_payload(cfg, load_snaps(cfg), meta)
    render(cfg, payload)
    return payload


def cmd_backfill(cfg):
    D = load_board(cfg, fetch=False)
    ts_list = D["tsList"]
    # 每个自然日取最后一个快照
    per_day = {}
    for t in ts_list:
        d = ts2dt(t).strftime("%Y-%m-%d")
        per_day[d] = t
    n = 0
    for d in sorted(per_day):
        at = per_day[d]
        recs = screen_at(D, at, cfg)
        save_snap(cfg, d, at, recs)
        n += 1
    print("[backfill] %d 天" % n)
    purge(cfg)
    payload = build_payload(cfg, load_snaps(cfg),
                            {"built": D.get("built"), "curLabel": D.get("curLabel"),
                             "curTs": D.get("curTs"), "tdHours": D.get("tdHours")})
    render(cfg, payload)
    return payload


def cmd_build(cfg):
    payload = build_payload(cfg, load_snaps(cfg))
    render(cfg, payload)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["run", "backfill", "build"])
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--workdir", default=os.getcwd())
    a = ap.parse_args()
    cfg = load_config(os.path.abspath(a.workdir))
    if a.action == "run":
        p = cmd_run(cfg, fetch=not a.no_fetch)
    elif a.action == "backfill":
        p = cmd_backfill(cfg)
    else:
        p = cmd_build(cfg)
    t = p["totals"]
    print("---")
    print("快照天数 %d | 累计入选 %d 部 | 48h增量合计 %.0f万" % (t["days"], t["n"], t["inc48"] / 1e4))
    if p["latest"]:
        print("最新 %s (%s)：%d 部" % (p["latest"]["date"], p["latest"]["asOf"], p["latest"]["count"]))


if __name__ == "__main__":
    main()
