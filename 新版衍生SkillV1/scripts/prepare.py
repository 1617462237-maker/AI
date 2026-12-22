# -*- coding: utf-8 -*-
"""准备阶段：读批量清单 → 归一化 → 快速定位 → 字幕带 OCR 取台词 → 翻译 → 生成 config.json。
只处理固定字幕带，不再全片 OCR；每条有自己的 layout。"""
import argparse, concurrent.futures, contextlib, glob, hashlib, json, os, re, subprocess, sys, time, urllib.request, math
import numpy as np
from common import get_ocr, probe_video

@contextlib.contextmanager
def _sc_lock(sc, work, name, timeout=1200):
    """同源缓存计算锁（2026-12-22）：同一源片的泰/印任务并发进入 prepare 时，
    只让一个进程算 auto_leftover / auto_scan / 音色表，其它进程等它算完直接读缓存，
    避免"并发时全都 miss、两份都重算"。锁文件在 separate_cache/.lock_<name>；
    持有进程已退出则自动清陈旧锁；超时报错兜底放行（退回各自重算，不影响正确性）。"""
    if not sc or not work or os.path.abspath(sc) == os.path.abspath(work):
        yield False
        return
    os.makedirs(sc, exist_ok=True)
    lp = os.path.join(sc, f".lock_{name}")
    got = False
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            got = True
            break
        except FileExistsError:
            pid = 0
            try:
                pid = int((open(lp, encoding="utf-8").read() or "0").strip())
            except Exception:
                pid = 0
            alive = False
            if pid:
                try:
                    import ctypes
                    k32 = ctypes.windll.kernel32
                    h = k32.OpenProcess(0x1000, False, pid)
                    if h:
                        code = ctypes.c_ulong(0)
                        k32.GetExitCodeProcess(h, ctypes.byref(code))
                        k32.CloseHandle(h)
                        alive = (code.value == 259)
                except Exception:
                    alive = True
            if not alive:
                try:
                    os.remove(lp)
                except Exception:
                    pass
                continue
            time.sleep(0.4)
    try:
        yield got
    finally:
        if got:
            try:
                os.remove(lp)
            except Exception:
                pass


HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
SKILL_DIR = os.path.dirname(HERE)

MODELS = r"C:/Users/HP/.workbuddy/models.json"
MODEL_ID = "qwen3.8-flash"


def call(script, *args):
    cmd = [PY, os.path.join(HERE, script), *[str(x) for x in args]]
    subprocess.run(cmd, check=True)


CJK = re.compile(r"[\u4e00-\u9fff]")
# 语种每秒可读字符数（实测 rate55 + atempo1.15 的上限：泰语≈26、印尼语≈30），
# 用于给翻译设字数预算（prepare 与 prewarm 共用）
CPS_CHAR = {"th": 26.0, "id": 30.0}

# 全片声明/贴片特征词：这些不是台词，命中一律剔除（两处防线：band_ocr + 这里）
BAN_CLAIM = ("本故事纯属虚构", "内容由AI生成", "热门短剧", "请勿模仿", "剧情虚构", "如有雷同")


def has_banned_text(t):
    t = t or ""
    low = t.lower()
    return any(k in t or k in low for k in BAN_CLAIM)


def translate(texts, target="西班牙语", budgets=None):
    """budgets: 可选，与 texts 等长的每句字数上限（按句时长预算）。
    给了预算就用带时长约束的 prompt，从源头压短译文，减少配音截断（2026-12-19）。"""
    if not texts:
        return []
    models = json.load(open(MODELS, encoding="utf-8"))
    m = next(x for x in models if x["id"] == MODEL_ID)
    use_budget = bool(budgets) and len(budgets) == len(texts) and all(b for b in budgets)
    if use_budget:
        items = [{"原文": t, "字数上限": int(b)} for t, b in zip(texts, budgets)]
        prompt = (f"把下面每行台词翻译成{target}，口语简短、适合配音朗读；"
                  f"输出必须是{target}文字，不要输出中文；"
                  f"每句译文要直接拿去配音：朗读必须塞进原句时长，所以每句译文的字符数"
                  f"绝对不能超过该条的“字数上限”，能精简就精简（省略冗余主语、用短词）；"
                  "只输出 JSON 数组，数组元素是每句的译文（字符串），顺序与输入一致，不要解释：\n"
                  + json.dumps(items, ensure_ascii=False))
    else:
        prompt = (f"把下面每行台词翻译成{target}，口语简短、适合配音朗读；"
                  f"输出必须是{target}文字，不要输出中文；"
                  "只输出 JSON 数组，顺序与输入一致，不要解释：\n" + json.dumps(texts, ensure_ascii=False))
    body = dict(model=MODEL_ID, messages=[{"role": "user", "content": prompt}],
                temperature=0.2, max_tokens=1800)
    req = urllib.request.Request(m["url"], data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + m["apiKey"],
                                          "Content-Type": "application/json"})
    last = ""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.load(r)
            content = d["choices"][0]["message"]["content"].strip()
            mm = re.search(r"\[.*\]", content, re.S)
            arr = json.loads(mm.group(0) if mm else content)
            if isinstance(arr, list) and len(arr) == len(texts):
                out = []
                for x in arr:
                    if isinstance(x, dict):
                        x = x.get("译文") or x.get("translation") or x.get("text") or next(iter(x.values()), "")
                    out.append(str(x).strip())
                arr = out
                if use_budget:
                    # 预算只是 prompt 约束：模型偶尔仍会超一点，直接接受（整批重试太慢），
                    # 只在日志里提示，真正的兜底是 tts 的合并/截断与 qc 告警。
                    over = [1 for t, x, b in zip(texts, arr, budgets) if len(x) > int(b) * 1.15 + 4]
                    if over:
                        print(f"[翻译] 提示：{len(over)}/{len(arr)} 句超出字数预算（已接受）", flush=True)
                # 非中文目标若返回中文，视为失败重试
                if "中文" not in target and "汉语" not in target and any(CJK.search(x) for x in arr):
                    last = "translation contains Chinese"
                else:
                    return arr
            last = f"len mismatch {len(arr) if isinstance(arr, list) else type(arr)}"
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(2 + attempt * 2)
    raise RuntimeError("翻译失败: " + last)


def band_ocr(src, band, fps, n, out_json, step=8, sub_cy=None, ban_texts=None):
    """逐帧 OCR 扫字幕带，按文本变化切句。
    - 上下留白 pad：band 常常只框到字幕第一行，第二行会被切掉
    - 多行拼接：同一句可能被 OCR 拆成多行
    - 相似度聚类 + 变体投票：抗字幕切换过渡帧的截断/混叠
    - 链式区间：相邻句不重叠
    - sub_cy：字幕所在水平线中心。字幕固定在这条线上，偏离超过 70px 的行
      （底部声明、角标、场景字）不算台词——这是 2026-12-19 的事故防线：
      字幕带被声明撑到 287px 时，声明被当成台词配了 7 句假对白。
    - ban_texts：全片常驻贴片/声明文本（来自 layout overlays），相似度 >=0.6 直接丢。
    """
    import cv2
    import difflib
    import numpy as np

    ocr = get_ocr()
    y0, y1 = band if band else [int(n * 0.6), int(n * 0.9)]
    # 全片声明/贴片特征词（底部免责声明、顶部剧名标签），命中一律不算台词
    BAN_KW = ("本故事纯属虚构", "内容由AI生成", "热门短剧", "请勿模仿", "剧情虚构",
              "如有雷同", "纯属虚构", "内容由ai生成", "本故事纯属", "请勿模仿")
    ban_texts = [t for t in (ban_texts or []) if t and len(t) >= 4]

    cap = cv2.VideoCapture(src)
    ok, fr0 = cap.read()
    if not ok:
        json.dump(dict(segments=[]), open(out_json, "w", encoding="utf-8"))
        return []
    H = fr0.shape[0]
    W0 = fr0.shape[1]
    # 裁剪高度是速度命门：RapidOCR 的 det 在图像高 >200px 时会触发尺寸放大，
    # 单次从 0.02s 暴涨到 0.67s（实测 pad32 比 pad6 慢 33 倍，还会把一行切成两行）。
    # 所以只裁字幕行本身，识别不出来再扩边重试。
    # 全帧识别：不做裁剪。裁剪虽然快 10 倍，但 band 被水印撑高时会把字幕切掉，
    # 有漏句风险；全帧虽然慢一点，但任何位置的字幕都不会漏。
    OY = [0]
    SC = 1.0

    def has_cjk(t):
        return any("\u4e00" <= c <= "\u9fff" for c in t)

    def norm_key(t):
        return "".join(ch.lower() for ch in t if ch.isalnum())

    def sim(a, b):
        return difflib.SequenceMatcher(None, norm_key(a), norm_key(b)).ratio()

    def is_banned(text):
        t = (text or "").strip()
        if not t:
            return False
        low = t.lower()
        if any(k in t or k in low for k in BAN_KW):
            return True
        for bt in ban_texts:
            if sim(t, bt) >= 0.6:
                return True
        return False

    def pick(res):
        """全帧 OCR 结果里挑字幕行：中心落在字幕带内、贴近字幕中心线、不是声明文本。
        返回 (字幕行, 其他文字框)。"""
        rows_ = []
        for it in (res or []):
            txt = it[1].strip()
            if not txt or float(it[2]) <= 0.4:
                continue
            ys = [p[1] for p in it[0]]
            xs = [p[0] for p in it[0]]
            bb = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
            cy = (bb[1] + bb[3]) / 2
            if cy < y0 - 25 or cy > y1 + 25:
                continue
            # 字幕固定在同一水平线上：偏离字幕中心线 >70px 的不是字幕
            # （底部声明/角落水印/场景招牌——它们由 scan_all_text 打码）
            if sub_cy is not None and abs(cy - sub_cy) > 70:
                continue
            if is_banned(txt):
                continue
            if (bb[2] - bb[0]) < 0.15 * W0:
                continue
            # 单行字幕的框高只有 50~70px（44px 字号 + 描边）。框高 >110px 说明
            # OCR 把画面里一整块多行文字（字幕+剧名+告示/奖状）合并成一个框了，
            # 当真字幕会让打码区覆盖大半个画面（实测 18/14 号糊了 25%~55% 画面）。
            # 这类大块不收进字幕，交给 scan_all_text 按实际文字逐块打码。
            if (bb[3] - bb[1]) > 110:
                continue
            rows_.append(dict(text=txt, conf=float(it[2]), bbox=bb))
        if not rows_:
            return None, []
        cj = [r for r in rows_ if has_cjk(r["text"])]
        pool = cj if cj else [r for r in rows_ if len(r["text"]) >= 2]
        if not pool:
            return None, []
        pool.sort(key=lambda r: r["bbox"][1])
        # 关键：同一个字幕带里可能同时有字幕、底部剧名、水印。全拼进 pool 后
        # bbox 取 union 会把 60px 的字幕撑到 368~766px（实测 18/14 号糊掉半个画面）。
        # 以最靠近字幕带中心的行为锚，只收锚附近的相邻行（覆盖两行字幕），
        # 远处的行（剧名/水印）留给 scan_all_text 单独处理。
        if len(pool) > 1:
            band_cy = sub_cy if sub_cy is not None else (y0 + y1) / 2
            pool.sort(key=lambda r: abs((r["bbox"][1] + r["bbox"][3]) / 2 - band_cy))
            anchor = (pool[0]["bbox"][1] + pool[0]["bbox"][3]) / 2
            pool = [r for r in pool
                    if abs((r["bbox"][1] + r["bbox"][3]) / 2 - anchor) < 90]
            pool.sort(key=lambda r: r["bbox"][1])
        text = "".join(r["text"] for r in pool)
        if is_banned(text):
            return None, []
        # 整行是《剧名》的不是台词（片头/片尾剧名标签），当场景文字交给 scan 打码
        t_strip = re.sub(r"^[《\s]+|[》\s]+$", "", text)
        if text.startswith("《") and text.endswith("》") and 4 <= len(t_strip) <= 40:
            return None, []
        bbox = [min(r["bbox"][0] for r in pool), min(r["bbox"][1] for r in pool),
                max(r["bbox"][2] for r in pool), max(r["bbox"][3] for r in pool)]
        others = [r["bbox"] for r in rows_ if not has_cjk(r["text"]) and len(r["text"]) >= 4] if cj else []
        return dict(text=text, bbox=bbox), others

    def ub(a, b):
        if not a:
            return b
        if not b:
            return a
        return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]

    def recompute(r):
        c = {}
        for v in r["variants"]:
            c[v] = c.get(v, 0) + 1
        mx = max(c.values())
        cand = [(v, k) for v, k in c.items() if k >= max(1, mx * 0.25)]
        r["rep"] = max(cand, key=lambda vk: (len(vk[0]), vk[1]))[0]

    def iou_box(a, b):
        x0 = max(a[0], b[0]); y0 = max(a[1], b[1])
        x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
        if x1 <= x0 or y1 <= y0:
            return 0.0
        inter = (x1 - x0) * (y1 - y0)
        ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / max(1, ua)

    rows = []
    other_hits = []
    i = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i % step == 0:
            best, others = pick(ocr(fr)[0])
            rows.append((i, best["text"] if best else "", best["bbox"] if best else None))
            for b2 in others:
                other_hits.append((i, b2))
        i += 1
    cap.release()
    if not rows:
        json.dump(dict(segments=[]), open(out_json, "w", encoding="utf-8"))
        return []

    # 1) 先按"有字/无字"切出字幕显示区间：连续 3 个采样点无字 = 字幕真的消失了。
    #    不能像以前那样用空帧去延长上一句，否则只出现 2 秒的字幕会被拉到全片。
    groups = []
    cur = None
    blank = 0
    for f, t, b in rows:
        if not t.strip():
            blank += 1
            if cur is not None and blank >= 3:
                groups.append(cur)
                cur = None
            continue
        blank = 0
        if cur is None:
            cur = dict(first=f, last=f, items=[(f, t, b)])
        else:
            cur["last"] = f
            cur["items"].append((f, t, b))
    if cur is not None:
        groups.append(cur)

    # 2) 每个显示区间内按相似度切句
    runs = []
    for g in groups:
        for f, t, b in g["items"]:
            if runs and runs[-1].get("gid") == id(g) and sim(t, runs[-1]["rep"]) >= 0.62:
                r = runs[-1]
                r["last"] = f
                r["n"] += 1
                r["variants"].append(t)
                r["bbox"] = ub(r["bbox"], b)
                recompute(r)
            else:
                runs.append(dict(rep=t, first=f, last=f, n=1, variants=[t], bbox=b, gid=id(g)))
    # 句边界不超过所属显示区间
    gmap = {id(g): g for g in groups}
    for r in runs:
        g = gmap.get(r.get("gid"))
        if g:
            r["first"] = max(r["first"], g["first"])
            r["last"] = min(r["last"], g["last"])

    # 只有 1 个采样点的抖动段丢掉（保留首尾，防止整段丢失）
    if len(runs) > 2:
        first_r, last_r = runs[0], runs[-1]
        runs = [r for r in runs if r["n"] >= 2 or r is first_r or r is last_r]

    # 合并相邻同句
    merged = []
    for r in runs:
        if merged and sim(r["rep"], merged[-1]["rep"]) >= 0.62:
            m = merged[-1]
            m["last"] = r["last"]
            m["n"] += r["n"]
            m["variants"] += r["variants"]
            m["bbox"] = ub(m["bbox"], r["bbox"])
            recompute(m)
        else:
            merged.append(dict(r))

    segs = []
    for idx, r in enumerate(merged):
        f0 = r["first"]
        last = max(r["last"], f0 + 1)
        segs.append(dict(f0=f0, last=last, text=r["rep"], bbox=r["bbox"] or [0, y0, 0, y1]))
    segs = [s for s in segs if s["text"].strip() and not is_banned(s["text"])]

    # 非中文成行文字（原片自带英文字幕/水印）按位置聚簇，输出成额外打码区
    oc = []
    for f, b in other_hits:
        placed = False
        for c in oc:
            if iou_box(b, c["bbox"]) > 0.5:
                c["items"].append(f)
                c["bbox"] = ub(c["bbox"], b)
                placed = True
                break
        if not placed:
            oc.append(dict(bbox=list(b), items=[f]))
    extra_boxes = []
    for c in oc:
        if len(c["items"]) < 2:      # 只出现 1 次多为 OCR 抖动
            continue
        bb = c["bbox"]
        fs = c["items"]
        extra_boxes.append(dict(x0=max(0, bb[0] - 8), x1=min(W0, bb[2] + 8),
                                y0=max(0, bb[1] - 6), y1=min(H, bb[3] + 6),
                                feather=0,
                                **{"from": max(0, min(fs) - 5), "to": min(i - 1, max(fs) + 5)},
                                note="补漏:band内非中文字"))

    json.dump(dict(segments=segs, extra_boxes=extra_boxes),
              open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return segs


def auto_leftover(src, regions, info, W, H, samples=0):
    """自动补漏：全帧 OCR 找字幕带/CTA/贴片之外的文字（场景招牌、手机屏、水印、片尾卡），
    直接生成打码区，替代人工逐条扫。

    采样密度是关键：以前全片只抽 20 帧（step≈23），只出现十几帧的场景文字
    （角色名标签、手机屏、片尾广告卡）会落在采样空隙里漏掉——实测 26 条里有 8 条漏码。
    现在默认每 8 帧一帧（与 band_ocr 同步），GPU 下 473 帧也只有 59 次 OCR ≈ 4 秒。"""
    import cv2
    ocr = get_ocr()
    n = info["frames"]
    step = 8 if not samples else max(1, n // samples)

    def ov(b, r):
        x0 = max(b[0], r["x0"]); x1 = min(b[2], r["x1"])
        y0 = max(b[1], r["y0"]); y1 = min(b[3], r["y1"])
        if x1 <= x0 or y1 <= y0:
            return 0.0
        return (x1 - x0) * (y1 - y0) / max(1, (b[2] - b[0]) * (b[3] - b[1]))

    def iou(a, b):
        x0 = max(a[0], b[0]); y0 = max(a[1], b[1])
        x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
        if x1 <= x0 or y1 <= y0:
            return 0.0
        inter = (x1 - x0) * (y1 - y0)
        ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / max(1, ua)

    # 采样点：均匀 + 末尾 8 帧（片尾卡只在最后几帧出现，均匀采样常漏）
    picks = set(range(0, n, step))
    picks |= set(range(max(0, n - 8), n))

    hits = []
    cap = cv2.VideoCapture(src)
    i = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        if i in picks:
            res, _ = ocr(fr)
            for it in (res or []):
                conf = float(it[2])
                if conf < 0.5:
                    continue
                xs = [p[0] for p in it[0]]; ys = [p[1] for p in it[0]]
                b = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
                bw, bh = b[2] - b[0], b[3] - b[1]
                if bw < 12 or bh < 10:
                    continue
                if bw > 0.85 * W or bh > 0.15 * H:      # 过大框基本是整块画面误判
                    continue
                if any(ov(b, r) > 0.5 for r in regions):
                    continue
                crop = fr[b[1]:b[3], b[0]:b[2]]
                if crop.size == 0:
                    continue
                g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                if cv2.Laplacian(g, cv2.CV_64F).var() < 100:   # 模糊/平坦区不算文字
                    continue
                hits.append((i, b, conf, it[1].strip()))
        i += 1
    cap.release()

    clusters = []
    for f, b, c, t in hits:
        for cl in clusters:
            if iou(b, cl["bbox"]) > 0.45:
                cl["items"].append((f, b, c, t))
                bb = cl["bbox"]
                cl["bbox"] = [min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3])]
                break
        else:
            clusters.append(dict(bbox=list(b), items=[(f, b, c, t)]))

    out = []
    for cl in clusters:
        fs = sorted(set(x[0] for x in cl["items"]))
        mx = max(x[2] for x in cl["items"])
        if len(fs) < 2 and mx < 0.62:     # 单帧且置信度不高 = OCR 误判
            continue
        bb = cl["bbox"]
        out.append(dict(x0=max(0, bb[0] - 10), x1=min(W, bb[2] + 10),
                        y0=max(0, bb[1] - 8), y1=min(H, bb[3] + 8), feather=0,
                        **{"from": max(0, fs[0] - 8), "to": min(n - 1, fs[-1] + 8)},
                        note=f"自动补漏:{len(fs)}帧:{cl['items'][0][3][:10]}"))
    if out:
        print(f"自动补漏 {len(out)} 处:", [(o["note"], f"y{o['y0']}-{o['y1']}") for o in out])
    return out


def asr_segments(src, work, fps, n):
    """Whisper 兜底：无 OCR 字幕段时用本地 ASR 切片（源语言台词）"""
    import subprocess
    exe = r"C:/Users/HP/whispercpp/Release/whisper-cli.exe"
    model = r"C:/Users/HP/whispercpp/ggml-small.bin"
    wav = os.path.join(work, "asr.wav")
    if not (os.path.exists(exe) and os.path.exists(model)):
        return []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", wav], check=True)
    out = os.path.join(work, "asr")
    subprocess.run([exe, "-m", model, "-l", "auto", "-f", wav, "-oj", "-of", out, "-np"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p = out + ".json"
    if not os.path.exists(p):
        return []
    d = json.load(open(p, encoding="utf-8"))
    segs = []
    for s in d.get("transcription", []):
        t = re.sub(r"\s+", " ", s.get("text", "")).strip(" -–—")
        # 去掉纯音效标注
        t2 = re.sub(r"\[[^\]]*\]|\([^)]*\)|♪", " ", t)
        t2 = re.sub(r"\s+", " ", t2).strip(" .,!?…")
        if len(t2) < 2:
            continue
        a0 = s["offsets"]["from"] / 1000.0
        a1 = s["offsets"]["to"] / 1000.0
        segs.append(dict(f0=int(round(a0 * fps)), last=max(int(round(a0 * fps)) + 2, int(round(a1 * fps)) - 1),
                         text=t2, bbox=[0, 0, 0, 0], from_asr=True))
    return segs


def sim_text(a, b):
    import difflib
    return difflib.SequenceMatcher(None, re.sub(r"\W+", "", a.lower()), re.sub(r"\W+", "", b.lower())).ratio()


def line_f0(wav_path, t0, t1, sr=16000):
    """一句语音的基频中位数（自相关法）"""
    import wave
    import numpy as np
    if not os.path.exists(wav_path):
        return None
    w = wave.open(wav_path)
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    w.close()
    seg = x[int(t0 * sr):int(t1 * sr)]
    out = []
    for i in range(0, len(seg) - 1024, 256):
        fr = seg[i:i + 1024]
        if np.sqrt((fr ** 2).mean()) < 0.025:
            continue
        f = fr - fr.mean()
        ac = np.correlate(f, f, 'full')[1023:]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        lo, hi = int(sr / 400), int(sr / 70)
        sl = ac[lo:hi]
        if len(sl) == 0:
            continue
        k = int(np.argmax(sl)) + lo
        if ac[k] > 0.5:
            out.append(sr / k)
    return float(np.median(out)) if out else None


def _read_wav16(path):
    import wave
    import numpy as np
    w = wave.open(path)
    sr = w.getframerate()
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    w.close()
    return sr, x


def line_f0_pyin(x, sr, t0, t1, fmax=380):
    """用 librosa.pyin 估计一句语音的基频中位数；无 librosa 时返回 None"""
    try:
        import librosa
    except Exception:
        return None
    import numpy as np
    seg = x[int(t0 * sr):int(t1 * sr)]
    if len(seg) < int(0.08 * sr):
        return None
    try:
        f0, vf, _ = librosa.pyin(seg, fmin=65, fmax=fmax, sr=sr, frame_length=2048, hop_length=128)
    except Exception:
        return None
    v = f0[vf & ~np.isnan(f0)]
    v = v[v >= 80]
    if len(v) == 0:
        return None
    return float(np.median(v))


def _source_md5(path):
    """源片指纹：大小 + 前 8MB + 后 1MB 的 md5（不读全文件，大文件也快）"""
    import hashlib
    h = hashlib.md5()
    sz = os.path.getsize(path)
    h.update(str(sz).encode())
    with open(path, "rb") as f:
        h.update(f.read(8 * 1024 * 1024))
        if sz > 9 * 1024 * 1024:
            f.seek(max(0, sz - 1024 * 1024))
            h.update(f.read(1024 * 1024))
    return h.hexdigest()


def assign_voices(src, segs, fps, work=None, cache_dir=None):
    """音色分配（2026-12-19 重写：解决男女混判、同人忽男忽女、串片）：
    1) 逐句测基频：优先用 demucs 分离后的 vocals，pyin 取有声帧中位数（失败回退自相关法）；
       短句窗口向两侧补到至少 0.45s，提高稳定性。
    2) 绝对音高带分档：男 <160Hz / 女 160~265 / 童 >265。不再用整条中位数做相对
       分档——整片中位数一变（如全是高音童声），整条的分档就歪。
    3) 时间平滑：相邻句同角色；孤立单句（左右同角色且与自己不同、音高差 <1.5 倍）
       并入两侧，避免同一个人一句男一句女。
    4) 音色表按【源片】隔离存档：cache_dir/voice_map.json，写源片指纹(md5)+句数+f0 序列；
       读时逐项校验，对不上就重算。同一源片的泰语/印尼语共用一份，但绝不跨源片串用
       （每个源片一个目录，指纹校验兜底）。
    """
    import hashlib
    import numpy as np
    work = work or os.path.dirname(os.path.abspath(src))
    # 快速命中（2026-12-22）：先用「源指纹 + 句边界指纹」校验缓存，命中直接返回，
    # 不再逐句跑 pyin（prepare 最大耗时项；同源泰/印只算一次）。与重算结果一致。
    _segs_key = hashlib.md5(json.dumps([[int(s["f0"]), int(s["last"])] for s in segs]).encode()).hexdigest()
    _src_key0 = _source_md5(src)
    _vmap0 = os.path.join(cache_dir or work, "voice_map.json")
    if os.path.exists(_vmap0):
        try:
            _vm0 = json.load(open(_vmap0, encoding="utf-8"))
            if (_vm0.get("src_md5") == _src_key0 and _vm0.get("n") == len(segs)
                    and _vm0.get("segs_key") == _segs_key and len(_vm0.get("voices", [])) == len(segs)):
                print("VOICES 复用同源片音色表(指纹命中):", _vm0["voices"])
                return list(_vm0["voices"]), _vm0.get("clusters", [])
        except Exception:
            pass
    wav16 = os.path.join(work, "src_audio16k.wav")
    if not os.path.exists(wav16):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", wav16],
                       check=True)
    # 优先用 demucs 分离后的人声（配乐干扰更小）
    use_wav = wav16
    voc = os.path.join(work, "vocals.wav")
    if os.path.exists(voc):
        voc16 = os.path.join(work, "vocals16k.wav")
        if not os.path.exists(voc16):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", voc, "-ac", "1", "-ar", "16000", voc16],
                           check=True)
        use_wav = voc16
    sr, x = _read_wav16(use_wav)

    vals = []
    for s in segs:
        t0, t1 = s["f0"] / fps, (s["last"] + 1) / fps
        if t1 - t0 < 0.45:          # 短句窗口太短基频测不稳，向两侧补到 0.45s
            mid = (t0 + t1) / 2
            t0, t1 = max(0.0, mid - 0.225), mid + 0.225
        v = line_f0_pyin(x, sr, t0, t1)
        if v is None:
            v = line_f0(use_wav, t0, t1)
        vals.append(round(v, 1) if v else None)

    n = len(segs)
    # ---------- 尝试复用同源片的音色表（先校验，不匹配就重算） ----------
    src_key = _source_md5(src)
    vmap_path = os.path.join(cache_dir or work, "voice_map.json")
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
    try:
        if os.path.exists(vmap_path):
            vm = json.load(open(vmap_path, encoding="utf-8"))
            same = (vm.get("src_md5") == src_key and vm.get("n") == n
                    and len(vm.get("voices", [])) == n)
            if same:
                for a, b in zip(vals, vm.get("f0") or []):
                    if a is None or b is None:
                        continue
                    if a / b > 1.4 or b / a > 1.4:
                        same = False
                        break
            if same:
                print("VOICES 复用同源片音色表:", vm["voices"],
                      "f0:", [round(v) if v else None for v in vals])
                return list(vm["voices"]), vm.get("clusters", [])
    except Exception:
        pass

    known = [v for v in vals if v]
    if not known:
        return ["female"] * n, []

    def band_role(v):
        if v is None:
            return None
        if v < 150:
            return "male"
        if v > 265:
            return "child"
        if v >= 170:
            return "female"
        return "grey"

    # 灰区归属（2026-12-19 修）：150~170Hz 正处男女交界，pyin 3Hz 的测量误差就能让整条翻面
    # （同一源 Sub_02：旧批 9男1女 ↔ 这次 7女3男）。灰区不硬判，按非灰区锚点的簇中位数
    # 取对数距离最近的角色；整条都在灰区时按整条中位一次性定档，保证全片同一角色。
    raw = [band_role(v) for v in vals]
    _anchor = {}
    for _r in ("male", "female", "child"):
        _xs = [v for v, rr in zip(vals, raw) if rr == _r and v]
        if _xs:
            _anchor[_r] = float(np.median(_xs))
    if _anchor:
        for _i, rr in enumerate(raw):
            if rr == "grey":
                v = vals[_i]
                raw[_i] = min(_anchor, key=lambda k: abs(math.log(v / _anchor[k]))) if v else "female"
    elif any(raw):
        _gm = float(np.median([v for v in vals if v]))
        _one = "female" if _gm >= 160 else "male"
        raw = [_one if r == "grey" else r for r in raw]
    roles = list(raw)
    for i in range(n):
        if roles[i] is None:
            roles[i] = roles[i - 1] if (i > 0 and roles[i - 1]) else (
                roles[i + 1] if (i + 1 < n and roles[i + 1]) else "female")

    def close_enough(vi, vj):
        if vi is None or vj is None:
            return True
        return max(vi, vj) / max(1e-6, min(vi, vj)) < 1.5

    for _ in range(6):
        changed = False
        for i in range(1, n - 1):
            if roles[i - 1] == roles[i + 1] and roles[i] != roles[i - 1] \
                    and close_enough(vals[i], vals[i - 1]) and close_enough(vals[i], vals[i + 1]):
                roles[i] = roles[i - 1]
                changed = True
        if not changed:
            break

    print("VOICES f0:", [round(v) if v else None for v in vals], "raw:", raw, "->", roles)
    clusters = []
    for role in ("male", "female", "child"):
        items = [i for i, rr in enumerate(roles) if rr == role]
        if items:
            cv = [vals[i] for i in items if vals[i] is not None]
            clusters.append(dict(items=items, med=float(np.median(cv)) if cv else None, role=role))
    try:
        tmp = vmap_path + ".tmp"
        json.dump(dict(src_md5=src_key, n=n, segs_key=_segs_key, voices=roles, f0=vals, clusters=clusters),
                  open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        os.replace(tmp, vmap_path)
    except Exception as e:
        print(f"[警告] 写音色表失败: {type(e).__name__}", flush=True)
    return roles, clusters


def s_norm(t):
    """去空白/标点，阿拉伯数字与常见中文数字统一，用于近似去重"""
    _d = {"0": "零", "1": "一", "2": "二", "3": "三", "4": "四", "5": "五",
          "6": "六", "7": "七", "8": "八", "9": "九"}
    t = t or ""
    t = "".join(_d.get(ch, ch) for ch in t)
    return "".join(ch for ch in t if ch.isalnum())


def s_sim(a, b):
    import difflib
    return difflib.SequenceMatcher(None, s_norm(a), s_norm(b)).ratio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="基础配置 JSON（含 src/out_dir/lang/work_dir/naming/tts 等）")
    ap.add_argument("--stem", default="", help="可选：覆盖 stem")
    ap.add_argument("--ocr-only", action="store_true",
                    help="只做到切句(segments.json)就退出，不做翻译/配置（供预热流水线分阶段用）")
    a = ap.parse_args()

    base = json.load(open(a.base, encoding="utf-8"))
    src = base["src"]
    stem = a.stem or base.get("stem") or os.path.splitext(os.path.basename(src))[0]
    work = base.get("work_dir") or os.path.join(SKILL_DIR, "_work", stem)
    os.makedirs(work, exist_ok=True)

    # 1) 归一化
    _T0 = time.time()
    def _t(msg):
        print(f"[profile] {msg}: {time.time()-_T0:.1f}s", flush=True)
    norm_path = os.path.join(work, "normalized.mp4")
    need_norm = not os.path.exists(norm_path)
    if not need_norm:
        # 已存在也要验尺寸：旧批次残留的 normalized.mp4 可能是 576x1024 / 854x480 等
        # 非常规尺寸，直接复用会让后续按错误尺寸定位打码、compose 报错中断
        _ni = probe_video(norm_path)
        if (_ni["width"], _ni["height"]) not in ((720, 1280), (1280, 720)):
            print(f"[归一化] 已有 normalized.mp4 尺寸 {_ni['width']}x{_ni['height']} 不合规，重新生成", flush=True)
            need_norm = True
    if need_norm:
        call("normalize.py", "--src", src, "--out", norm_path,
             "--fps", base.get("fps", 25))

    _t("normalize")
    # 2) 快速定位（每条自己的 layout）
    layout_path = os.path.join(work, "layout.json")
    if not os.path.exists(layout_path):
        call("locate.py", "--src", norm_path, "--out", layout_path)
    _t("locate")
    layout = json.load(open(layout_path, encoding="utf-8"))

    # 3) 字幕带 OCR 取台词
    segs_path = os.path.join(work, "segments.json")
    if not os.path.exists(segs_path):
        # 字幕中心线：优先用 layout 的 subtitle_center，但若它落在底部条带
        # （y>86%H，就是被常驻声明带偏了）则不采用，仅靠 ban 过滤兜底
        _sc = layout.get("subtitle_center") or [0, 0]
        _H = layout["video"]["height"]
        _sub_cy = _sc[1] if 0 < _sc[1] < 0.86 * _H else None
        _ban = [o.get("text", "") for o in layout.get("overlays", [])]
        band_ocr(norm_path, layout.get("band"), layout["video"]["fps"], layout["video"]["frames"],
                 segs_path, sub_cy=_sub_cy, ban_texts=_ban)
    segs_data = json.load(open(segs_path, encoding="utf-8"))
    segs = segs_data["segments"]
    _n0 = len(segs)
    segs = [x for x in segs if not has_banned_text(x.get("text", ""))]
    if len(segs) < _n0:
        print(f"[过滤] 剔除 {_n0 - len(segs)} 句声明/贴片文本", flush=True)
    band_extra = segs_data.get("extra_boxes", [])
    if not segs:
        print("字幕带 OCR 无结果，启用 ASR 兜底")
        segs = asr_segments(norm_path, work, layout["video"]["fps"], layout["video"]["frames"])
        json.dump(dict(segments=segs, extra_boxes=band_extra),
                  open(segs_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    elif base.get("asr_crosscheck", True) and not segs_data.get("asr_done"):
        # ASR 交叉校验（2026-12-19 改为始终执行、逐段比对）：
        # ① 原片字幕是"长条字幕"（一条字幕盖 4~5 句对白）→ 用 ASR 细分段替换（继承打码框）
        # ② 任何有人声但没字幕覆盖的时间段 → 补成台词（原来只在 ASR 段数 >= OCR×1.6
        #    才启动，偶然漏 1 句就悄悄过去了，表现为"某个人物没有配音"）
        try:
            _fps = layout["video"]["fps"]
            _dur = layout["video"]["frames"] / _fps
            _asr = asr_segments(norm_path, work, _fps, layout["video"]["frames"])
            if _asr:
                new_segs = []
                replaced = 0
                for x in segs:
                    span = (x["last"] - x["f0"]) / _fps
                    inner = [a for a in _asr
                             if a["f0"] >= x["f0"] - 5 and a["last"] <= x["last"] + 5]
                    if span > 2.5 and len(inner) >= 2:
                        for a_s in inner:
                            a_c = dict(a_s)
                            a_c["bbox"] = x.get("bbox") or [0, 0, 0, 0]   # 继承打码区
                            new_segs.append(a_c)
                        replaced += 1
                    else:
                        new_segs.append(x)
                add = []
                for a_s in _asr:
                    a0, a1 = a_s["f0"] / _fps, (a_s["last"] + 1) / _fps
                    if a1 - a0 < 0.35:
                        continue
                    if a0 >= _dur or a1 > _dur + 0.3:
                        continue
                    # 去重（2026-12-19 收紧）：ASR 时间与字幕时间有轻微偏移，
                    # 只按"重叠 >0.5s"会把已识别的短句重复补进来（Apa? + Apa?）。
                    # 判重三条任一命中即认为已有字幕：重叠 >25%、起点相差 <0.6s 且文本相似、
                    # 或落在已有句的 ±0.5s 范围内。
                    dup = False
                    for y in new_segs:
                        y0_, y1_ = y["f0"] / _fps, (y["last"] + 1) / _fps
                        ovl = max(0.0, min(a1, y1_) - max(a0, y0_))
                        if ovl > 0.25 * (a1 - a0):
                            dup = True
                            break
                        if abs(a0 - y0_) < 0.6 and sim_text(a_s["text"], y.get("text", "")) >= 0.45:
                            dup = True
                            break
                        if y0_ - 0.35 <= a0 and a1 <= y1_ + 0.35:
                            dup = True
                            break
                    if dup:
                        continue
                    a_c = dict(a_s)
                    a_c["bbox"] = None      # ASR 段没有字幕框，用字幕中心窄带打码
                    add.append(a_c)
                    new_segs.append(a_c)    # 补进来的段也参与后续判重
                if replaced or add:
                    # 注意：下面的 add 已并入 new_segs，不能再 + add（否则重复一句）
                    print(f"ASR 交叉校验：替换长字幕 {replaced} 条、补漏 {len(add)} 句"
                          f"（OCR {len(segs)} 句 / ASR {len(_asr)} 段 → 最终 {len(new_segs)} 句）", flush=True)
                    segs = sorted(new_segs, key=lambda x: x["f0"])
                    json.dump(dict(segments=segs, extra_boxes=band_extra, asr_done=True),
                              open(segs_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as _e:
            print(f"[警告] ASR 交叉校验失败（主流程继续）: {type(_e).__name__}", flush=True)

    # 去除"整句 + 其中半句"重复（卡拉OK式分行字幕切换时会出现）：
    # 半句文本是整句子串、且时间与整句重叠 → 丢半句（否则同一句话配两遍）
    _keep = []
    for i, sx in enumerate(segs):
        _drop = False
        _tx = (sx.get("text") or "").strip()
        for j, sy in enumerate(segs):
            if i == j or not _tx:
                continue
            _ty = (sy.get("text") or "").strip()
            if (len(_ty) > len(_tx) and sx["f0"] <= sy["last"] and sy["f0"] <= sx["last"]
                    and _tx in _ty):
                _drop = True
                break
        if not _drop:
            _keep.append(sx)
    if len(_keep) < len(segs):
        print(f"[过滤] 去除整句/半句重复 {len(segs) - len(_keep)} 句", flush=True)
        segs = _keep

    # 完全相同文本且时间重叠（ASR 补漏与 OCR 重复）→ 只留跨度更大的一条
    if len(segs) > 1:
        _ord = sorted(range(len(segs)), key=lambda k: -(segs[k]["last"] - segs[k]["f0"]))
        _drop = set()
        for _i in _ord:
            if _i in _drop:
                continue
            _a = segs[_i]
            _ta = (_a.get("text") or "").strip()
            if not _ta:
                continue
            for _j in _ord:
                if _j == _i or _j in _drop:
                    continue
                _b = segs[_j]
                _tb = (_b.get("text") or "").strip()
                if not _tb:
                    continue
                if s_norm(_tb) != s_norm(_ta) and s_sim(_tb, _ta) < 0.80:
                    continue
                _ov = min(_a["last"], _b["last"]) - max(_a["f0"], _b["f0"])
                _short = min(_a["last"] - _a["f0"], _b["last"] - _b["f0"]) + 1
                if _ov > 0.5 * _short:
                    _drop.add(_j)
        if _drop:
            print(f"[过滤] 去除同文本重叠重复 {len(_drop)} 句", flush=True)
            segs = [s for k, s in enumerate(segs) if k not in _drop]

    if a.ocr_only:
        json.dump(dict(segments=segs, extra_boxes=band_extra, asr_done=True),
                  open(segs_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"OCR_DONE {stem} lines={len(segs)}", flush=True)
        return

    _t("band_ocr")
    # 4) 翻译
    from common import lang_profile
    prof = lang_profile(base["lang"])
    target = "西班牙语（墨西哥）" if base["lang"] == "es-MX" else (
        "印尼语" if base["lang"] == "id" else "英语" if base["lang"] == "en" else
        "西班牙语" if base["lang"].startswith("es") else "泰语" if base["lang"] == "th" else prof["label_zh"])
    cache_path = os.path.join(work, "translations.json")
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    # 预热共享缓存（按语种隔离，键=原文）：命中就跳过翻译请求
    _pw = os.environ.get("SD_PREWARM_DIR") or base.get("prewarm_dir") or ""
    _pw_tr = os.path.join(_pw, f"tr_{base['lang']}.json") if _pw else ""
    if _pw_tr and os.path.exists(_pw_tr):
        try:
            _shared = json.load(open(_pw_tr, encoding="utf-8"))
            _hit = 0
            for k, v in _shared.items():
                if v and k not in cache:
                    cache[k] = v
                    _hit += 1
            if _hit:
                print(f"[预热] 翻译缓存命中 {_hit} 句", flush=True)
        except Exception:
            pass
    todo = [s["text"] for s in segs if s["text"] and s["text"] not in cache]
    # 译文长度预算（2026-12-19）：按"本句开口→下一句开口"可用的时长 × 语种每秒可读字符数
    # 给每句设字数上限，让翻译从源头写短，减少配音因塞不下被截断 / 超速。
    # 每秒字符数来自实测：泰语 rate55+atempo1.15 下约 26、印尼语约 30。
    budget_of = {}
    if base["lang"] in CPS_CHAR:
        _fps = float(layout["video"]["fps"])
        _dur = layout["video"]["frames"] / _fps
        _ls = sorted(segs, key=lambda x: x["f0"])
        for _i, _s in enumerate(_ls):
            _t0 = _s["f0"] / _fps
            _nxt = _ls[_i + 1]["f0"] / _fps if _i + 1 < len(_ls) else _dur
            _allowed = max(0.25, _nxt - _t0 - 0.05)
            budget_of[_s["text"]] = max(8, int(round(_allowed * CPS_CHAR[base["lang"]])))
    for i in range(0, len(todo), 20):
        batch = todo[i:i + 20]
        _bs = [budget_of.get(t, 0) for t in batch] if budget_of else None
        arr = translate(batch, target, budgets=_bs)
        for k, v in zip(batch, arr):
            cache[k] = v
        json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if _pw_tr and cache:
        try:
            os.makedirs(_pw, exist_ok=True)
            _old = json.load(open(_pw_tr, encoding="utf-8")) if os.path.exists(_pw_tr) else {}
            _new = {k: v for k, v in cache.items() if v and k not in _old}
            if _new:
                _old.update(_new)
                _tmp = _pw_tr + f".{os.getpid()}.tmp"
                json.dump(_old, open(_tmp, "w", encoding="utf-8"), ensure_ascii=False)
                os.replace(_tmp, _pw_tr)
        except Exception as _e:
            print(f"[警告] 写共享翻译缓存失败: {type(_e).__name__}", flush=True)

    _t("translate")
    # 5) 生成 config
    from common import lang_profile
    prof = lang_profile(base["lang"])
    info = layout["video"]
    W, H = info["width"], info["height"]
    band = layout.get("band")
    landscape = H < W
    fs = 44 if H > W else 36
    stroke = 8 if H > W else 6
    # 字幕中心：横屏默认用基础配置 subtitle_center_y（红框位置，1280x720 约 640）；
    # 竖屏优先用**实际字幕文字框**的中心 —— layout 的 band 会被画面里的水印/角标撑大，
    # 用它算中点会出现字幕跑到画面中间的情况（实测偏差可达 300px）。
    scy = base.get("subtitle_center_y")
    if scy is None and landscape:
        scy = int(H * 0.89)   # 1280x720 → 640，对应播放器截图红框
    maxw = int(W * 0.96)   # 2026-12-19 0.90→0.96：减少长句子幕被截断加"…"（仍固定 44px/最多 2 行）

    regions = []
    # 打码：不再整条字幕带全程糊。按每句字幕实际文字框 + 只在说话那几秒打码。
    tight = base.get("mask_mode", "tight") != "full"
    sub_boxes = [s["bbox"] for s in segs
                 if s.get("bbox") and len(s["bbox"]) == 4 and s["bbox"][2] > s["bbox"][0] and s["bbox"][3] > s["bbox"][1]]
    if scy is not None:
        cy = int(scy)
    elif sub_boxes:
        cy = int(np.median([(b[1] + b[3]) / 2 for b in sub_boxes]))
    else:
        cy = layout["subtitle_center"][1]
    if tight and sub_boxes:
        for s in segs:
            b = s.get("bbox") or [0, 0, 0, 0]
            if b[2] > b[0] and b[3] > b[1]:
                x0, x1 = max(0, b[0] - 30), min(W, b[2] + 30)
                y0, y1 = max(0, b[1] - 8), min(H, b[3] + 8)
            else:
                x0, x1, y0, y1 = 0, W, max(0, cy - 40), min(H, cy + 40)
            regions.append(dict(x0=x0, x1=x1, y0=y0, y1=y1, feather=6,
                                **{"from": max(0, int(s["f0"]) - 13),
                                   "to": min(info["frames"] - 1, int(s["last"]) + 13),
                                   "note": "字幕:" + str(s["text"])[:14]}))
    elif band:
        # ASR 兜底句没有文字框：仍按每句时间段打码，纵向收窄到字幕中心附近的窄带
        fth = 10
        # 固定 64px 半高 = 全高 64px。不能按 band 高度推算——原片无字幕时
        # locate 的 band 是兜底大范围（07 号 358px），按 22% 算出来 156px，
        # 一句字幕就糊掉 12% 画面。
        half = 32
        for s in segs:
            regions.append(dict(x0=0, x1=W, y0=max(0, cy - half), y1=min(H, cy + half), feather=fth,
                                **{"from": max(0, int(s["f0"]) - 13),
                                   "to": min(info["frames"] - 1, int(s["last"]) + 13),
                                   "note": "字幕(ASR):" + str(s["text"])[:12]}))
    e = 10
    for o in layout.get("overlays", []):
        b = o["bbox"]
        if band and b[1] >= band[0] - 6 and b[3] <= band[1] + 6:
            continue
        regions.append(dict(x0=max(0, b[0] - e), x1=min(W, b[2] + e),
                            y0=max(0, b[1] - e), y1=min(H, b[3] + e), feather=0,
                            **{"from": max(0, o["first_frame"] - 10),
                               "to": min(info["frames"] - 1, o["last_frame"] + 10),
                               "note": ("片尾卡" if o.get("is_endcard") else "贴片") + ":" + o["text"][:18]}))
    # band 内非中文成行文字（原片英文字幕/水印）
    regions.extend(band_extra)
    # 自动补漏：全帧稀疏 OCR 找场景内文字（字幕带/CTA/贴片之外），替代人工逐条扫
    # 同源缓存（2026-12-22）：同源多语种只扫一次，按「打码区+尺寸+帧数」指纹校验
    if base.get("auto_extra", True):
        _sc = base.get("separate_cache") or work
        with _sc_lock(_sc, work, "auto_leftover"):
            _samples = int(base.get("auto_extra_samples", 0))
            _sig = hashlib.md5(json.dumps(
                [[r.get("x0"), r.get("x1"), r.get("y0"), r.get("y1"), r.get("from"), r.get("to")] for r in regions]
                + [[W, H, info["frames"], _samples]]).encode()).hexdigest()
            _al_p = os.path.join(_sc, "auto_leftover.json")
            _al = None
            if os.path.abspath(_sc) != os.path.abspath(work) and os.path.exists(_al_p):
                try:
                    _c = json.load(open(_al_p, encoding="utf-8"))
                    if _c.get("sig") == _sig:
                        _al = _c.get("regions") or []
                        print(f"auto_leftover 复用同源结果 {len(_al)} 处", flush=True)
                except Exception:
                    _al = None
            if _al is None:
                _al = auto_leftover(norm_path, regions, info, W, H, samples=_samples)
                if os.path.abspath(_sc) != os.path.abspath(work):
                    try:
                        os.makedirs(_sc, exist_ok=True)
                        _tmp = _al_p + f".{os.getpid()}.tmp"
                        json.dump(dict(sig=_sig, regions=_al), open(_tmp, "w", encoding="utf-8"), ensure_ascii=False)
                        os.replace(_tmp, _al_p)
                    except Exception as _e:
                        print(f"[警告] 写 auto_leftover 缓存失败: {type(_e).__name__}", flush=True)
            regions.extend(_al)

    # 按原片每句音高判定说话人：男(<145Hz) / 女(145-225Hz) / 童声(>225Hz)。
    # 先逐句算基频，再用整体分布校正阈值，避免整片女声被误判成童声。
    _t("auto_leftover+regions")
    _v_sc = base.get("separate_cache") or work
    with _sc_lock(_v_sc, work, "voices"):
        voices_by_line, _clusters = assign_voices(norm_path, segs, info["fps"],
                                                  cache_dir=_v_sc)
    # 人工覆盖：base config 里 "voice_overrides": {"S03": "male", ...}（灰区判不准时兜底）
    _vov = base.get("voice_overrides") or {}
    if _vov:
        for _i in range(len(segs)):
            _k = f"S{_i + 1:02d}"
            if _k in _vov:
                voices_by_line[_i] = _vov[_k]
        print(f"音色覆盖 voice_overrides: {_vov}", flush=True)
    _t("assign_voices")

    lines = []
    for i, s in enumerate(segs):
        txt = cache.get(s["text"], s["text"])
        if not txt:
            continue
        lines.append(dict(key=f"S{i+1:02d}", f0=int(s["f0"]), f1=max(int(s["f0"]) + 2, int(s["last"])),
                          text=txt, voice=voices_by_line[i], zh=s["text"]))

    # 补漏：locate 只认稳定贴片，场景内文字（手机屏幕/招牌/片尾卡）需全片扫描后补打码。
    # 内置自动扫描：字幕框/贴片之外的所有文字一次性扫出，不再依赖外部手工跑 scan_all_text。
    # 已有 extra_blur_regions 的（人工指定或上一轮结果）跳过，避免每次重跑都扫一遍。
    extra = [dict(r) for r in base.get("extra_blur_regions", [])]
    if base.get("auto_scan", True) and not extra:
        _sc2 = base.get("separate_cache") or work
        try:
            with _sc_lock(_sc2, work, "auto_scan"):
                _sig2 = hashlib.md5(json.dumps(
                    [[r.get("x0"), r.get("x1"), r.get("y0"), r.get("y1"), r.get("from"), r.get("to")] for r in regions]
                    + [[W, H, info["frames"], cy, fs]]).encode()).hexdigest()
                _as_p = os.path.join(_sc2, "auto_scan.json")
                _ss = None
                if os.path.abspath(_sc2) != os.path.abspath(work) and os.path.exists(_as_p):
                    try:
                        _c2 = json.load(open(_as_p, encoding="utf-8"))
                        if _c2.get("sig") == _sig2:
                            _ss = _c2.get("regions") or []
                            print(f"全片扫描补漏 复用同源结果 {len(_ss)} 处", flush=True)
                    except Exception:
                        _ss = None
                if _ss is None:
                    from scan_all_text import scan_regions
                    _ss = scan_regions(norm_path, [W // 2, cy], [W // 2, max(24, int(fs * 1.1))],
                                       regions, W, H, info["frames"])
                    if os.path.abspath(_sc2) != os.path.abspath(work):
                        try:
                            os.makedirs(_sc2, exist_ok=True)
                            _tmp2 = _as_p + f".{os.getpid()}.tmp"
                            json.dump(dict(sig=_sig2, regions=_ss or []), open(_tmp2, "w", encoding="utf-8"), ensure_ascii=False)
                            os.replace(_tmp2, _as_p)
                        except Exception as _e2:
                            print(f"[警告] 写 auto_scan 缓存失败: {type(_e2).__name__}", flush=True)
                    if _ss:
                        print(f"全片扫描补漏 {len(_ss)} 处", flush=True)
                if _ss:
                    extra = extra + _ss
        except Exception as _e:
            print(f"[警告] 自动全片扫描失败（主流程继续）: {type(_e).__name__}: {str(_e)[:80]}", flush=True)
    cfg = dict(base)
    cfg.update(src=norm_path, stem=stem, work_dir=work, total_frames=info["frames"],
               subtitle=dict(style=dict(fill="#FFFFFF", stroke="#000000", stroke_width=stroke,
                                        font_size=fs, max_width=maxw, center=[W // 2, cy])),
               cta=dict(enabled=True, text=prof["cta"],
                        style=dict(fill="#FFE600", stroke="#000000", stroke_width=max(4, stroke - 2),
                                   font_size=max(20, int(fs * 0.78)), max_width=int(W * 0.62),
                                   center=[W // 2, max(24, int(fs * 1.1))]), frames=[0, None]),
               blur_regions=regions + extra, lines=lines, layout=layout)
    json.dump(cfg, open(os.path.join(work, "config.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"PREPARED {stem} {W}x{H} {info['fps']}fps {info['frames']}f lines={len(lines)} regions={len(regions)}")
    print("config:", os.path.join(work, "config.json"))


if __name__ == "__main__":
    main()
