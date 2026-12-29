# -*- coding: utf-8 -*-
"""批前准备 —— 固化「定位素材 → 朝向体检 → 测片尾 → 建任务」。

以后每批不再临时复制 batch_x.py，直接用这个脚本：
  python scripts/prep_batch.py --pending pending.json --out tasks_x.json [--date 261228] [--create]

--pending 取 scan_feishu.py 产出的 pending.json（每条含 title/cn/yc/lang_raw）。
--out     输出的任务表（无 --create 时只写素材/片尾信息，--create 时顺带建任务）。

铁律（2026-12-28 用户定）：
- 成片时长 60~150 秒、40 条上限、倍速 1.15 —— 参数在 config.json，**不许为凑条数改**；
- 原片横屏（width>height）→ 平台前端会拦「模板与原片朝向不一致」→ 标 hold 跳过，等用户给横屏模板；
- 素材多少条就出多少条，不补不重跑。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ec_api  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_TAIL = os.path.join(HERE, "static_tail.py")
TPL_CACHE = os.path.join(HERE, "templates.json")
WORK = r"C:/Users/HP/WorkBuddy/spaces/2026_12_10_11-49-23/work/端原生261222"

# 语种 → (templateId, 剧名槽位 index)
TPL = {
    "en": ("2120070209343934464", 1),
    "es": ("2130118922315313152", 0),
    "id": ("2130933288644661248", 2),
    "th": ("2133123566189170688", 0),
    "pt": ("2137355116118847488", 0),
}

PT_HINT = ("ã", "õ", "ç", "ção", "ões", "ães", "não", "você", "meu", "minha", "seu", "sua",
           "grátis", "episódios", "filho", "filha", "marido", "mulher", "homem", "garoto",
           "garota", "padrinho", "madrinha", "bilionário", "bilionária", "cozinheiro")
ES_HINT = ("á", "é", "í", "ó", "ú", "ñ", "¿", "¡", " el ", " la ", " los ", " las ", " mi ",
           " un ", " una ", " del ", " por ", "secreto", "secreta", "esposa", "esposo", "novia",
           "reina", "padrino", "mami", "niñera", "empleada", "venganza", "bestia", "magnate",
           "contrato", "limpiadora", "vagabundo", "cuervo", "sindicato", "patrón", "heredero",
           "asistente", "gemelos", "regreso", "falsa", "falso", "amo", "drama")


def log(m):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), m), flush=True)


def clean_name(s):
    """去符号留空格：保留中文/泰文/拉丁字母(含重音)/数字/空格，撇号删掉，中英边界补空格。
    2026-12-29 修：原正则不认泰文（\\u0e00-\\u0e7f）→ 泰语剧的任务名被吃成 `AI剪--SYY-<日期>`。"""
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^\u4e00-\u9fff\u0e00-\u0e7fA-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff0-9 ]+", " ", s)
    s = re.sub(r"([A-Za-z0-9\u00c0-\u00ff])([\u4e00-\u9fff\u0e00-\u0e7f])", r"\1 \2", s)
    s = re.sub(r"([\u4e00-\u9fff\u0e00-\u0e7f])([A-Za-z0-9\u00c0-\u00ff])", r"\1 \2", s)
    return re.sub(r" +", " ", s).strip()


def detect_lang(title, lang_raw=None):
    """语种判定：**剧名文字特征优先**（飞书「原语言」经常标错，2026-12-28 实测有泰剧被标西语）。
    泰文字符 → th；葡语强特征(ã/õ/ç) → pt；再看飞书标注；最后按西语词特征 → es，否则 en。"""
    t = title or ""
    if re.search(r"[\u0e00-\u0e7f]", t):
        return "th"
    low = " " + t.lower() + " "
    if any(k in low for k in PT_HINT):
        return "pt"
    for l in (lang_raw or []):
        s = str(l)
        if "葡" in s:
            return "pt"
        if "西" in s:
            return "es"
        if "英" in s:
            return "en"
        if "泰" in s:
            return "th"
        if "印尼" in s:
            return "id"
    if any(k in low for k in ES_HINT):
        return "es"
    return "en"


def templates():
    """模板缓存：首次从平台拉，之后读本地 templates.json"""
    if not os.path.exists(TPL_CACHE):
        d = ec_api.mcp("get_system_clipTemplate_list", {"pageNum": 1, "pageSize": 100})
        rows = d.get("rows") if isinstance(d, dict) else None
        if rows:
            json.dump(rows, open(TPL_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        return json.load(open(TPL_CACHE, encoding="utf-8"))
    except Exception:
        return []


def strip_private(o):
    if isinstance(o, dict):
        return {k: strip_private(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, list):
        return [strip_private(v) for v in o]
    return o


def build_texts(lang, title):
    """按语种取模板，把剧名写进剧名槽（只填正文，不带《》）"""
    tid, slot = TPL[lang]
    rows = templates()
    hit = [x for x in rows if str(x.get("templateId")) == str(tid)]
    if not hit:
        raise RuntimeError("模板 %s 不在缓存里，先跑一次 templates() 刷新" % tid)
    t = strip_private(hit[0])
    texts = t.get("texts") or []
    if slot >= len(texts):
        raise RuntimeError("模板 %s 槽位 %d 越界" % (tid, slot))
    texts[slot]["content"] = title
    return tid, texts, t.get("endVideoAssetId")


def search_materials(keyword, page_size=100):
    """按剧名关键词拉素材集（REST /material/list）"""
    d = ec_api.rest("/material/list", {"name": keyword, "pageNum": 1, "pageSize": page_size})
    rows = (d.get("data") or {}).get("rows") or []
    return [x for x in rows if x.get("episode")]


def locate(rec):
    """定位素材：中文剧名 → 路径剧名段 → 原剧名 → 冒号前一段"""
    title = (rec.get("title") or "").strip()
    cn = (rec.get("cn") or "").strip()
    yc = (rec.get("yc") or "").strip()
    seg = yc.split("/")[2] if len(yc.split("/")) > 2 else ""
    kws = [k for k in (cn, seg, title) if k]
    for sep in (":", "：", "—", "-"):
        if sep in title:
            kws.append(title.split(sep)[0].strip())
    for kw in kws:
        rows = search_materials(kw)
        if not rows:
            continue
        groups = {}
        for x in rows:
            groups.setdefault(x.get("dramaName") or "", []).append(x)
        dn, ys = max(groups.items(), key=lambda kv: len(kv[1]))
        ys.sort(key=lambda x: int(x.get("episode") or 0))
        return dn, ys[:15], len(ys), kw
    return None, [], 0, None


def tail_of(mid, idx):
    """测片尾静帧 T → 裁剪值 T−0.5（T≤0.5 不裁）。
    缓存文件名必须带 materialId：复用别的剧的文件会测出错的片尾值（2026-12-28 踩过）。"""
    d = ec_api.mcp("get_material_material_id", {"material_id": int(mid)})
    url = d.get("url") or ""
    if not url:
        return None, None
    fp = os.path.join(WORK, "src", "m%s.mp4" % mid)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    if not (os.path.exists(fp) and os.path.getsize(fp) > 5_000_000):
        try:
            urllib.request.urlretrieve(url, fp)
        except Exception:
            return None, None
    if not (os.path.exists(fp) and os.path.getsize(fp) > 5_000_000):
        return None, None
    try:
        out = subprocess.run([sys.executable, STATIC_TAIL, fp, "20"],
                             capture_output=True, text=True, timeout=180).stdout
    except Exception:
        return None, None
    m = re.search(r"静帧≈([\d.]+)s", out)
    if not m:
        return None, None
    T = float(m.group(1))
    return T, round(max(0.0, T - 0.5), 2)


def create_task(rec, cfg, date):
    """建任务 + 认领（参数一次带齐，定死）"""
    title = rec["title"]
    lang = rec["lang"]
    tid, texts, end_asset = build_texts(lang, title)
    name = ("AI剪-%s-SYY-%s" % (clean_name(title), date))[:100].rstrip()
    payload = {
        "taskName": name,
        "materialIds": [int(x) for x in rec["mids"]],
        "clipModeId": int(cfg["clipModeId"]),
        "templateId": int(tid),
        "texts": texts, "images": [], "stickers": [],
        "endVideoAssetId": int(end_asset) if end_asset else None,
        "transcriptModel": "qwen-audio-3.0-asr-flash", "translateEnabled": True,
        "durationMin": float(cfg["durationMin"]), "durationMax": float(cfg["durationMax"]),
        "startRepeatLimit": int(cfg["startRepeatLimit"]),
        "outputCount": int(cfg["outputCount"]), "playSpeed": float(cfg["playSpeed"]),
        "durationFilterManual": bool(cfg.get("durationFilterManual", True)),
        "startRepeatFilterManual": bool(cfg.get("startRepeatFilterManual", True)),
        "outputCountFilterManual": bool(cfg.get("outputCountFilterManual", True)),
        "teamId": int(cfg["teamId"]), "episodeStart": 1, "episodeEnd": len(rec["mids"]),
    }
    c = ec_api.mcp_once("post_tool_highlight_fragment", payload)
    task_id = str(c.get("taskId") or "")
    if not task_id:
        return None, "建任务失败：" + json.dumps(c, ensure_ascii=False)[:120]
    ec_api.mcp("put_task_team_task_id_owner", {"task_id": int(task_id), "ownerId": "20260811000139127"})
    return {"taskId": task_id, "taskName": name}, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pending")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default=time.strftime("%y%m%d"))
    ap.add_argument("--create", action="store_true", help="顺带建任务（不建只写素材/片尾）")
    a = ap.parse_args()

    pending = json.load(open(a.pending, encoding="utf-8"))
    cfg = ec_api.clip_params()
    out = []
    for i, rec in enumerate(pending, 1):
        r = {"i": i, "title": (rec.get("title") or "").strip(), "cn": (rec.get("cn") or "").strip(),
             "path": (rec.get("yc") or "").strip(), "lang": detect_lang(rec.get("title"), rec.get("lang_raw"))}
        dn, ys, total, kw = locate(rec)
        if not ys:
            r["error"] = "no_material"
            out.append(r)
            log("%-42s 找不到素材" % r["title"][:42])
            continue
        r["dramaName"] = dn
        r["mids"] = [int(x["materialId"]) for x in ys]
        r["ep_count"] = total
        r["hit_kw"] = kw
        w = ys[0].get("width") or 0
        h = ys[0].get("height") or 0
        r["size"] = "%dx%d" % (w, h)
        if w and h and w > h:
            r["hold"] = True
            r["hold_reason"] = "原片横屏 %dx%d，竖屏模板会被平台朝向校验拦住，等横屏模板" % (w, h)
            r["mids"] = []
            out.append(r)
            log("%-42s 横屏 %dx%d → 搁置" % (r["title"][:42], w, h))
            continue
        T, tail = tail_of(r["mids"][0], i)
        r["tail_static"] = T
        r["tail"] = tail
        out.append(r)
        log("%-42s %s %d 集 tail=%s" % (r["title"][:42], r["lang"], len(r["mids"]), tail))
        if a.create:
            task, err = create_task(r, cfg, a.date)
            if err:
                r["error"] = err
                log("  建任务失败：%s" % err)
            else:
                r.update(task)
                r["dirName"] = r["title"]
                log("  建任务 %s" % task["taskId"])
            time.sleep(1)
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for r in out if r.get("taskId"))
    hold = sum(1 for r in out if r.get("hold"))
    miss = sum(1 for r in out if r.get("error") == "no_material")
    log("写出 %s：任务 %d 部，搁置 %d 部，缺素材 %d 部" % (a.out, ok, hold, miss))
    return 0


if __name__ == "__main__":
    sys.exit(main())
