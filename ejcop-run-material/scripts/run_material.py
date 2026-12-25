#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""易投跑量素材采集。

日期窗口 -> 素材指标报表 -> 合并消耗 >= 阈值 -> 按单日峰值归目录 -> 素材库按 fileId 精确定位 -> 下载校验 -> 窗口内按文件名去重。

用法示例:
  python run_material.py --start 2026-12-09 --end 2026-12-11 \
      --out "C:/苏月圆/0海外/小独家/12.11" --state ./ejcop_state_live.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

BASE = "https://adinte.ejcop.com/prod-api"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
COVER_FID = re.compile(r"/previews/[^/]+/(\d+)/")
AD_SUFFIX = re.compile(r"(\.(?:mp4|mov|m4v))_\d+$", re.I)


# ---------------- HTTP ----------------
def http_json(url, token, method="GET", payload=None, timeout=90):
    headers = {"Authorization": "Bearer " + token, "User-Agent": UA, "Accept": "application/json"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers, data=body, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_token(args):
    if args.token:
        return open(args.token, encoding="utf-8").read().strip()
    with open(args.state, encoding="utf-8") as f:
        st = json.load(f)
    for c in st.get("cookies", []):
        if c.get("name") == "International-Admin-Token":
            return c["value"]
    raise SystemExit("登录态里没有 International-Admin-Token，先跑 scripts/refresh_token.py")


# ---------------- 报表 ----------------
def fetch_day(date_str, token, spend_min=None, upload_from=None, upload_to=None):
    rows, page = [], 1
    params = {"startDate": date_str, "endDate": date_str, "pageNum": page, "pageSize": 100}
    if spend_min is not None:
        params["spendMin"] = spend_min
    if upload_from:
        params["uploadStartDate"] = upload_from
    if upload_to:
        params["uploadEndDate"] = upload_to
    while True:
        params["pageNum"] = page
        q = urllib.parse.urlencode(params)
        data = http_json(BASE + "/ad/tiktok/report/material-metric/list?" + q, token)
        batch = data.get("rows") or []
        rows += batch
        total = data.get("total") or 0
        if not batch or len(rows) >= total:
            break
        page += 1
    return rows


def fetch_range(start, end, token):
    """整周一次性拉取（pageSize 必须 <=100，接口对大 pageSize 返回空）。"""
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({"startDate": start, "endDate": end,
                                    "pageNum": page, "pageSize": 100})
        data = http_json(BASE + "/ad/tiktok/report/material-metric/list?" + q, token)
        batch = data.get("rows") or []
        rows += batch
        total = data.get("total") or 0
        if not batch or len(rows) >= total or page > 40:
            break
        page += 1
    return rows


def collect_whole(start, end, token):
    """按整周拉取，每条素材的消耗归到它自己的 uploadTime 日期（搜索自定义列=上传时间口径）。"""
    rows = fetch_range(start, end, token)
    lo = dt.date.fromisoformat(start)
    hi = dt.date.fromisoformat(end)
    agg = {}
    for r in rows:
        spend = float(r.get("spend") or 0)
        if spend <= 0:
            continue
        ut = (r.get("uploadTime") or "")[:10]
        try:
            ud = dt.date.fromisoformat(ut)
        except Exception:
            ud = None
        if ud is None or not (lo <= ud <= hi):
            continue          # 上传时间不在窗口内的不要
        m = COVER_FID.search(r.get("coverUrl") or "")
        fid = m.group(1) if m else None
        key = fid or f"name:{r.get('uploadUser')}|{r.get('videoName')}"
        a = agg.get(key)
        if not a:
            a = agg[key] = {
                "fileId": fid, "uploadUser": r.get("uploadUser"), "videoName": r.get("videoName"),
                "coverUrl": r.get("coverUrl"), "days": {}, "videoId": r.get("videoId"),
            }
        ds = ud.isoformat()
        a["days"][ds] = round(a["days"].get(ds, 0) + spend, 2)
        if r.get("coverUrl"):
            a["coverUrl"] = r["coverUrl"]
    return agg


def collect(start, end, token):
    """按天拉取，返回 {key: agg}，key 优先用素材库 fileId。"""
    day = dt.date.fromisoformat(start)
    last = dt.date.fromisoformat(end)
    agg = {}
    while day <= last:
        ds = day.isoformat()
        rows = fetch_day(ds, token)
        for r in rows:
            spend = float(r.get("spend") or 0)
            if spend <= 0:
                continue
            m = COVER_FID.search(r.get("coverUrl") or "")
            fid = m.group(1) if m else None
            key = fid or f"name:{r.get('uploadUser')}|{r.get('videoName')}"
            a = agg.get(key)
            if not a:
                a = agg[key] = {
                    "fileId": fid, "uploadUser": r.get("uploadUser"), "videoName": r.get("videoName"),
                    "coverUrl": r.get("coverUrl"), "days": {}, "videoId": r.get("videoId"),
                }
            a["days"][ds] = round(a["days"].get(ds, 0) + spend, 2)
            if r.get("coverUrl"):
                a["coverUrl"] = r["coverUrl"]
        day += dt.timedelta(days=1)
    return agg


def parse_daily_rules(spec):
    """解析 '2026-12-23:100,2026-12-24:100,2026-12-25:50' -> [(date_iso, min_spend), ...]"""
    out = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        d, sp = part.split(":", 1)
        out.append((dt.date.fromisoformat(d.strip()).isoformat(), float(sp)))
    if not out:
        raise ValueError("--daily-rules 格式应为 YYYY-MM-DD:门槛，逗号分隔")
    return out


def collect_daily_rules(rules, token, upload_from=None, upload_to=None):
    """按「单日门槛」采集（2026-12-25 固化，261221~261225 批次口径）：
    每条规则独立查 startDate=endDate=当天 + spendMin=门槛 + uploadStartDate/uploadEndDate，
    满足任一天门槛的素材入选（按 videoId 去重），归档到窗口内命中日消耗最高的一天（并列取更早一天）。
    与 --threshold 的「窗口合并消耗」口径互斥。"""
    uni = {}
    for d, sp in rules:
        rows = fetch_day(d, token, spend_min=sp, upload_from=upload_from, upload_to=upload_to)
        cnt = 0
        for r in rows:
            if float(r.get("spend") or 0) < sp:
                continue
            vid = r.get("videoId") or f"{r.get('uploadUser')}|{r.get('videoName')}"
            it = uni.get(vid)
            if it is None:
                it = uni[vid] = {
                    "videoId": r.get("videoId"), "uploadUser": r.get("uploadUser"),
                    "videoName": r.get("videoName"), "coverUrl": r.get("coverUrl"),
                    "fileId": (COVER_FID.search(r.get("coverUrl") or "") or [None, None])[1],
                    "sourceFileId": r.get("sourceFileId"),
                    "tagEntryUserFileId": r.get("tagEntryUserFileId"),
                    "uploadTime": r.get("uploadTime"), "days": {},
                }
            it["days"][d] = round(it["days"].get(d, 0) + float(r["spend"]), 2)
            cnt += 1
        print("  指标日 %s 消耗≥%g: 命中 %d 条" % (d, sp, cnt))

    out = []
    for vid, it in uni.items():
        # 峰值日 = 消耗最高的一天，并列取更早日期（与 fetch_261225.py 口径一致）
        peak = min(it["days"].items(), key=lambda kv: (-kv[1], kv[0]))[0]
        it["peakDay"] = peak
        it["total"] = round(sum(it["days"].values()), 2)
        out.append(it)
    out.sort(key=lambda x: (-x["total"], x.get("videoName") or ""))
    return out


# ---------------- 素材库 ----------------
def norm_name(name):
    return AD_SUFFIX.sub(r"\1", name or "")


def search_library(keyword, token):
    q = urllib.parse.urlencode({"parentId": "", "keyword": keyword, "scope": "subtree",
                                "filesOnly": "true", "pageNum": 1, "pageSize": 50})
    data = http_json(BASE + "/assets/drive/files?" + q, token)
    return data.get("rows") or []


def resolve_file(item, token):
    """用 coverUrl 的 fileId 精确定位素材库文件；返回详情 dict 或 None。"""
    base_name = norm_name(item["videoName"]).rsplit(".", 1)[0]
    keys = [base_name]
    if len(base_name) > 24:
        keys.append(base_name[:24])
    if len(base_name) > 14:
        keys.append(base_name[-14:])
    seen, cands = set(), []
    for k in keys:
        if not k or k in seen:
            continue
        seen.add(k)
        for r in search_library(k, token):
            cands.append(r)
        if item["fileId"] and any(str(r.get("fileId")) == str(item["fileId"]) for r in cands):
            break
    if not cands:
        return None
    if item["fileId"]:
        exact = [r for r in cands if str(r.get("fileId")) == str(item["fileId"])]
        if exact:
            return pick(exact)
        return None
    same = [r for r in cands if norm_name(r.get("fileName")) == base_name]
    return pick(same) if same else None


def pick(rows):
    rows = sorted(rows, key=lambda r: r.get("fileSize") or 0)
    return rows[-1]


def file_detail(uid, token):
    d = http_json(BASE + "/assets/drive/files/" + str(uid), token)
    return d.get("data") or d.get("rows") or d


def target_name(lib, upload_user=None):
    """2026-12-18 用户定：下载文件名用回素材库里视频自带的原名，不加上传人前缀。"""
    fname = lib.get("fileName") or ""
    ext = (lib.get("extendName") or "").lstrip(".")
    if ext and not fname.lower().endswith("." + ext.lower()):
        fname = fname + "." + ext
    return fname


# ---------------- 下载 ----------------
def report_download_access(video_id, token):
    """素材指标报表行内『下载』按钮背后的接口。

    返回 (完整下载 URL, 保存文件名)。fileName 就是人工点击下载时浏览器的保存名：
    f-<源素材ID>-<原视频名>.mp4（2026-12-24 用户定：必须用这个名字）。
    """
    acc = http_json(BASE + "/ad/tiktok/report/material-metric/download-access", token,
                    method="POST", payload={"videoId": video_id})
    data = acc.get("data") or {}
    url = data.get("url") or ""
    if url and not url.startswith("http"):
        url = BASE + (url if url.startswith("/") else "/" + url)
    return url, (data.get("fileName") or "")


class BrowserFetcher:
    """用 Playwright 持久化 profile 的请求上下文下载素材文件。

    2026-12-24：素材指标『下载』链接（/prod-api/assets/drive/download/<id>）有风控，
    urllib 直接 GET 返回 403；persistent context 的 ctx.request.get 带完整登录态/指纹，
    能取回与人工点击一致的文件字节。
    """

    def __init__(self, profile, headless=True):
        self.profile = profile
        self.headless = headless
        self._pw = None
        self._ctx = None

    def start(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            self.profile, headless=self.headless,
            args=["--no-sandbox", "--no-first-run", "--no-default-browser-check"],
            viewport={"width": 1440, "height": 900})
        page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        page.goto("https://adinte.ejcop.com/tiktok/report/material-metric",
                  wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)
        if "/login" in page.url:
            # profile 存了记住的账号（ad_username/ad_password cookie），登录页已回填，点「登录」即可
            try:
                page.locator("button", has_text="登录").first.click(timeout=8000)
                page.wait_for_timeout(4500)
            except Exception:  # noqa: BLE001
                pass
            if "/login" in page.url:
                raise RuntimeError("易投登录态失效且无法自动登录（profile=%s），先跑 scripts/refresh_token.py 或手动登录一次" % self.profile)
        self.token = next((c["value"] for c in self._ctx.cookies() if c["name"] == "International-Admin-Token"), "")
        if not self.token:
            raise RuntimeError("浏览器上下文里没有 International-Admin-Token（profile=%s）" % self.profile)
        return self

    def access(self, video_id):
        """在浏览器上下文里调素材指标『下载』接口（必须与下载同一会话，否则下载链接 403）。"""
        hdr = {"Authorization": "Bearer " + self.token, "International-Admin-Token": self.token,
               "Content-Type": "application/json"}
        r = self._ctx.request.post(BASE + "/ad/tiktok/report/material-metric/download-access",
                                   data=json.dumps({"videoId": video_id}), headers=hdr)
        if r.status != 200:
            raise RuntimeError("download-access HTTP %s" % r.status)
        data = (r.json() or {}).get("data") or {}
        url = data.get("url") or ""
        if url and not url.startswith("http"):
            url = BASE + (url if url.startswith("/") else "/" + url)
        return url, (data.get("fileName") or "")

    def get(self, url, timeout=300000):
        r = self._ctx.request.get(url, timeout=timeout)
        if r.status != 200:
            raise RuntimeError("HTTP %s" % r.status)
        return r.body()

    def close(self):
        try:
            if self._ctx is not None:
                self._ctx.close()
        except Exception:  # noqa: BLE001
            pass
        finally:
            if self._pw is not None:
                try:
                    self._pw.stop()
                except Exception:  # noqa: BLE001
                    pass
            self._ctx = None
            self._pw = None



def file_md5(path, limit=None):
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def find_same_content(out_root, days, size, md5):
    """窗口内找同内容文件（先比大小，再比 md5），用于避免同内容换名重复下载。"""
    if not size:
        return None
    for d in days:
        sub = os.path.join(out_root, d)
        if not os.path.isdir(sub):
            continue
        for f in os.listdir(sub):
            # 2026-12-18 修复: 跳过 .part 临时文件，否则会把正在下载的文件当同内容副本，删掉后丢失
            if f.endswith(".part"):
                continue
            p = os.path.join(sub, f)
            if not os.path.isfile(p) or os.path.getsize(p) != size:
                continue
            if file_md5(p) == md5:
                return p
    return None


F_NAME_RE = re.compile(r"^f-\d+-")


def download(uid, token, dest_dir, expect_name, expect_size, force=False, out_root=None, days=None,
             video_id=None, fetcher=None, allow_legacy_name=False, only_web=True):
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, expect_name)
    if os.path.exists(path) and not force and only_web:
        # 仅跳过「本批清单已标 done 且大小一致」的文件，避免把别的来源文件当作已下载
        if expect_size and os.path.getsize(path) == expect_size:
            return "skip", path

    # 2026-12-24 改口径：下载走「素材指标」报表行内『下载』按钮同一接口
    # （POST /ad/tiktok/report/material-metric/download-access {videoId}），
    # 返回的 fileName 就是人工点击下载时浏览器的保存名：f-<源素材ID>-<原视频名>.mp4。
    # 该链接有风控，urllib 直连 403，要用浏览器上下文（fetcher）取字节。
    url, dl_name, via_browser = "", "", False
    if video_id and fetcher is not None:
        try:
            url, dl_name = fetcher.access(video_id)
            via_browser = bool(url)
        except Exception:  # noqa: BLE001
            url, dl_name, via_browser = "", "", False
    if not url:
        if uid is None:
            return "fail", "素材指标下载接口无返回，且无素材库 fileId 可回退"
        # 回退：素材库文件级下载（旧接口，fileName 是 U<上传人ID>-<名>，不是人工点击的名字）
        acc = http_json(BASE + "/assets/drive/files/%s/download-access" % uid, token, method="POST", payload={})
        data = acc.get("data") or {}
        url = data.get("url")
        if not url:
            return "fail", "no download url: %s" % json.dumps(acc, ensure_ascii=False)[:160]
        dl_name = data.get("fileName") or expect_name
    if not allow_legacy_name and not F_NAME_RE.match(dl_name or ""):
        return "fail", ("拒绝保存非 f- 前缀文件名（dl_name=%r，via_browser=%s）。"
                        "2026-12-25 铁律：必须 f-<源素材ID>-<原名>，不静默回退旧命名" % (dl_name, via_browser))
    if dl_name and dl_name != expect_name:
        expect_name = dl_name
        path = os.path.join(dest_dir, expect_name)
        if os.path.exists(path) and not force and only_web and expect_size and os.path.getsize(path) == expect_size:
            return "skip", path
    tmp = path + ".part"
    try:
        if via_browser:
            raw = fetcher.get(url)
            with open(tmp, "wb") as fo:
                fo.write(raw)
        else:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as fo:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    fo.write(chunk)
        got = os.path.getsize(tmp)
        with open(tmp, "rb") as f:
            head = f.read(12)
        if expect_size and got != expect_size:
            os.remove(tmp)
            return "fail", "size %s != %s" % (got, expect_size)
        if b"ftyp" not in head and expect_name.lower().endswith((".mp4", ".mov", ".m4v")):
            os.remove(tmp)
            return "fail", "not a valid mp4"
        # 同内容换名：窗口里已有这份内容，就不留第二份，把已有的挪到峰值日目录
        # （只在本批窗口内查重迁移，绝不从往期批次目录复制文件）
        if out_root and days and only_web:
            dup = find_same_content(out_root, days, got, file_md5(tmp))
            if dup:
                os.remove(tmp)
                # 2026-12-18 修复: 迁移时用期望的目标文件名(原名)，不能沿用来源可能带 .part 的名字
                dst = os.path.join(dest_dir, expect_name)
                if os.path.dirname(os.path.abspath(dup)) != os.path.abspath(dest_dir):
                    shutil.move(dup, dst)
                return "moved", dst
        os.replace(tmp, path)
        return "done", path
    except Exception as e:  # noqa: BLE001
        if os.path.exists(tmp):
            os.remove(tmp)
        return "fail", str(e)


# ---------------- 窗口内查重 ----------------
def dedupe_window(out_root, days, apply=False):
    groups = defaultdict(list)
    for d in days:
        sub = os.path.join(out_root, d)
        if not os.path.isdir(sub):
            continue
        for f in os.listdir(sub):
            p = os.path.join(sub, f)
            if os.path.isfile(p):
                groups[f].append(p)
    dups = {k: v for k, v in groups.items() if len(v) > 1}
    moved = []
    if apply and dups:
        q = os.path.join(out_root, "_重复")
        for name, paths in dups.items():
            # 保留更新日期目录里的那份
            paths = sorted(paths, key=lambda p: p, reverse=True)
            for p in paths[1:]:
                dst = os.path.join(q, os.path.basename(os.path.dirname(p)), name)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(p, dst)
                moved.append(dst)
    return dups, moved


# ---------------- 主流程 ----------------
def export_list(a, hits):
    """导出消耗名单（纯数据，不碰素材）。支持 .csv / .xlsx。"""
    days = []
    d = dt.date.fromisoformat(a.start)
    last = dt.date.fromisoformat(a.end)
    while d <= last:
        days.append(d.isoformat())
        d += dt.timedelta(days=1)
    header = (["序号", "上传人", "视频名", "fileId"] +
              [x[5:].replace("-", ".") for x in days] +
              ["%d天合计" % len(days), "峰值日"])
    rows = []
    for i, h in enumerate(hits, 1):
        rows.append([i, h["uploadUser"], h["videoName"], h.get("fileId") or ""] +
                    [round(h["days"].get(x, 0), 2) for x in days] +
                    [h["total"], h["peakDay"][5:].replace("-", ".")])

    path = os.path.abspath(a.export)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if path.lower().endswith((".xlsx", ".xls")):
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        wb = Workbook()
        ws0 = wb.active
        ws0.title = "仅名称"
        ws0.append(["素材名称"])
        for r in rows:
            ws0.append([r[2]])
        ws0.column_dimensions["A"].width = 90
        ws = wb.create_sheet("消耗名单")
        ws.append(header)
        for r in rows:
            ws.append(r)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="4472C4")
            c.alignment = Alignment(horizontal="center")
        for i, w in enumerate([6, 12, 56, 14] + [11] * len(days) + [12, 10], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        wb.save(path)
    else:
        import csv
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=False)
    ap.add_argument("--end", required=False)
    ap.add_argument("--out", default=None, help="素材下载根目录；--list-only 时可不填")
    ap.add_argument("--threshold", type=float, default=100.0)
    ap.add_argument("--state", default="./ejcop_state_live.json")
    ap.add_argument("--token", default=None)
    ap.add_argument("--list-only", action="store_true", help="只出消耗名单，不下素材（纯报表查询）")
    ap.add_argument("--export", default=None, help="名单导出路径，支持 .csv / .xlsx")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dedupe-apply", action="store_true", help="把窗口内同名重复的旧副本挪到 _重复")
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--whole-window", action="store_true", help="整周一次拉取并按 uploadTime 归档（搜索自定义列=上传时间口径）；按天查为空时用这个")
    ap.add_argument("--profile", default="C:/Users/HP/.browser_profiles/adinte",
                    help="下载用浏览器持久化 profile（存了易投登录态，默认 C:/Users/HP/.browser_profiles/adinte）")
    ap.add_argument("--no-browser", action="store_true",
                    help="不用浏览器上下文下载（默认拒绝回退旧命名；须配合 --allow-legacy-name）")
    ap.add_argument("--daily-rules", default=None,
                    help="按单日门槛采集，如 '2026-12-23:100,2026-12-24:100,2026-12-25:50'（261221~261225 口径；与合并阈值互斥）")
    ap.add_argument("--upload-from", default=None, help="报表列表查询的上传时间起（配合 --daily-rules）")
    ap.add_argument("--upload-to", default=None, help="报表列表查询的上传时间止（配合 --daily-rules）")
    ap.add_argument("--upload-month", action="store_true",
                    help="上传时间自动设为窗口起始日所在月的 1 号 ~ 窗口结束日（261221~261225 的『本月上传』口径）")
    ap.add_argument("--allow-legacy-name", action="store_true",
                    help="允许回退旧接口/非 f- 文件名（默认禁止，避免产出 U<上传人ID>-... 的错名文件）")
    a = ap.parse_args()
    if not a.list_only and not a.out:
        ap.error("--out 必填；只想看名单请加 --list-only")

    if not a.daily_rules and (not a.start or not a.end):
        ap.error("非 --daily-rules 模式必须提供 --start 和 --end")
    daily_rules = parse_daily_rules(a.daily_rules) if a.daily_rules else None
    if daily_rules:
        dates = [d for d, _ in daily_rules]
        a.start, a.end = min(dates), max(dates)
        if a.upload_month:
            a.upload_from = a.start[:8] + "01"
            a.upload_to = a.end

    need_dl = not a.list_only and not a.dry_run
    token = None
    try:
        token = load_token(a)
    except Exception as e:  # noqa: BLE001
        print("[info] 本地 token/state 不可用（%s），改由浏览器上下文提供登录态" % e)

    if need_dl and a.no_browser and not a.allow_legacy_name:
        raise SystemExit("--no-browser 会回退旧接口产出非 f- 文件名；2026-12-25 起默认禁止（确需旧名请加 --allow-legacy-name）")

    fetcher = None
    if not a.no_browser and (need_dl or token is None):
        try:
            fetcher = BrowserFetcher(a.profile).start()
            if token is None:
                token = fetcher.token
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if any(k in msg.lower() for k in ("lock", "singleton", "profile", "process")):
                msg += "（提示：该 profile 可能被另一个 Chrome 实例占用导致 cookie 未加载，先关闭占用它的窗口再重跑）"
            if a.allow_legacy_name or (not need_dl and token is not None):
                print("[警告] 浏览器上下文启动失败: %s" % msg)
            else:
                raise SystemExit("浏览器上下文启动失败，拒绝静默回退：%s" % msg)

    if token is None:
        raise SystemExit("无可用 International-Admin-Token，先跑 refresh_token.py 或检查 profile 登录态")

    if daily_rules:
        print("按日门槛 %s  上传时间 %s~%s" % (a.daily_rules, a.upload_from or "不限", a.upload_to or "不限"))
        hits = collect_daily_rules(daily_rules, token, a.upload_from, a.upload_to)
        print("窗口 %s ~ %s  去重后命中 %d 条（按单日门槛）" % (a.start, a.end, len(hits)))
    else:
        agg = collect_whole(a.start, a.end, token) if a.whole_window else collect(a.start, a.end, token)
        hits = []
        for a_item in agg.values():
            total = round(sum(a_item["days"].values()), 2)
            if total < a.threshold:
                continue
            peak_day = min(a_item["days"].items(), key=lambda kv: (-kv[1], kv[0]))[0]
            a_item["total"] = total
            a_item["peakDay"] = peak_day
            hits.append(a_item)
        hits.sort(key=lambda x: -x["total"])
        print("窗口 %s ~ %s  命中 %d 条（合并消耗 >= %g）" % (a.start, a.end, len(hits), a.threshold))
    for i, h in enumerate(hits, 1):
        print("  %2d  %9.2f  %s  %s  %s" % (i, h["total"], h["peakDay"][5:].replace("-", "."),
                                            h["uploadUser"], h["videoName"]))

    if a.export:
        export_list(a, hits)
        print("名单: %s" % a.export)

    if a.list_only or a.dry_run:
        return

    days_all = []
    if os.path.isdir(a.out):
        days_all = sorted(d for d in os.listdir(a.out)
                          if re.fullmatch(r"\d{2}\.\d{2}", d) and os.path.isdir(os.path.join(a.out, d)))

    stats = {"done": 0, "skip": 0, "moved": 0, "fail": 0}
    fails, manifest = [], []
    for h in hits:
        lib = resolve_file(h, token)
        uid = (lib.get("userFileId") or lib.get("id")) if lib else None
        detail = file_detail(uid, token) if uid else (lib or {})
        size = detail.get("fileSize") or (lib or {}).get("fileSize")
        name = target_name(detail, h["uploadUser"]) or norm_name(h["videoName"])
        sub = os.path.join(a.out, h["peakDay"][5:].replace("-", "."))
        if not lib and (fetcher is None or not h.get("videoId")):
            stats["fail"] += 1
            fails.append({"name": name, "reason": "素材库里按 fileId 找不到"})
            continue
        status, info = download(uid, token, sub, name, size, force=a.force, out_root=a.out, days=days_all,
                                video_id=h.get("videoId"), fetcher=fetcher,
                                allow_legacy_name=a.allow_legacy_name)
        stats[status] = stats.get(status, 0) + 1
        if status == "fail":
            fails.append({"name": name, "reason": info})
        manifest.append({"file": os.path.basename(info) if status != "fail" else name,
                         "dir": os.path.basename(sub), "size": size, "spend": h["total"],
                         "days": h["days"], "peakDay": h["peakDay"], "status": status,
                         "videoName": h["videoName"], "uploadUser": h["uploadUser"]})

    if fetcher is not None:
        fetcher.close()

    days = sorted({h["peakDay"][5:].replace("-", ".") for h in hits}) or []
    dups, moved = dedupe_window(a.out, days_all or days, apply=a.dedupe_apply)

    print("\n新增 %d / 跳过 %d / 迁移 %d / 失败 %d" % (stats.get("done", 0), stats.get("skip", 0),
                                                     stats.get("moved", 0), stats.get("fail", 0)))
    for d in days:
        sub = os.path.join(a.out, d)
        n = len([f for f in os.listdir(sub) if os.path.isfile(os.path.join(sub, f))]) if os.path.isdir(sub) else 0
        print("  %s: %d 条" % (d, n))
    if dups:
        print("窗口内同名重复 %d 组%s：" % (len(dups), "（已挪到 _重复）" if a.dedupe_apply else ""))
        for name, paths in dups.items():
            print("  %s -> %s" % (name, " | ".join(paths)))
    else:
        print("窗口内同名重复：0 组")
    if fails:
        print("失败明细：")
        for f in fails:
            print("  %s  %s" % (f["name"], f["reason"]))

    mp = a.manifest or os.path.join(a.out, "manifest.json")
    os.makedirs(a.out, exist_ok=True)
    with open(mp, "w", encoding="utf-8") as f:
        json.dump({"window": [a.start, a.end], "threshold": a.threshold,
                   "daily_rules": a.daily_rules, "uploadFrom": a.upload_from, "uploadTo": a.upload_to,
                   "naming": "f-<sourceFileId>-<videoName>.mp4" if not a.allow_legacy_name else "legacy-allowed",
                   "stats": stats, "items": manifest, "duplicates": list(dups.keys())},
                  f, ensure_ascii=False, indent=1)
    print("清单: %s" % mp)
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()
