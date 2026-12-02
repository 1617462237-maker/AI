#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TikTok 卡审视频自动清理脚本（API 路径）

功能：
  scan   — 扫描卡审（拒审 + 审核超时）广告及其视频，只出报告，不删除
  clean  — 扫描后分批删除违规视频素材（被广告引用的自动跳过）
  doctor — 校验 Access Token 并预览当前拒审/审核中广告数量

仅使用 Python 标准库。凭证读取顺序：--token 参数 > 环境变量 TIKTOK_ACCESS_TOKEN > config.json。
配置默认路径：~/.workbuddy/tiktok-cleaner/config.json（模板见 skill assets/config.example.json）
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

# Windows 控制台 UTF-8 输出
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_CONFIG_DIR = Path.home() / ".workbuddy" / "tiktok-cleaner"
DEFAULT_CONFIG = DEFAULT_CONFIG_DIR / "config.json"
BASE_URL = "https://business-api.tiktok.com/open_api/v1.3"
MOCK_SUGGESTED_URL = "http://127.0.0.1:18765"  # 本地模拟服务器（测试/演练用）

# 判定为「视频被广告引用」的错误特征（平台返回的 code / message）
IN_USE_CODES = {"60600", "60604", "60605", "60013", "60014"}
IN_USE_KEYWORDS = ("used", "in use", "being used", "associated", "referenced",
                   "in_service", "引用", "使用中", "关联", "被使用")
NOT_FOUND_CODES = {"60100", "60101", "60102", "40105"}
NOT_FOUND_KEYWORDS = ("not exist", "not found", "does not exist", "不存在")

REJECTED_MARKERS = ("reject", "disapprov", "违规", "拒审", "未通过")
AUDIT_MARKERS = ("audit", "review", "审核", "再审")


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- 配置加载

def load_config(path):
    cfg = {}
    if path and Path(path).exists():
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    elif DEFAULT_CONFIG.exists():
        with open(DEFAULT_CONFIG, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    else:
        log(f"[warn] 未找到配置文件 {path or DEFAULT_CONFIG}，仅使用命令行参数/环境变量")
    return cfg


def get_token(cfg, cli_token):
    if cli_token:
        return cli_token
    if os.environ.get("TIKTOK_ACCESS_TOKEN"):
        return os.environ["TIKTOK_ACCESS_TOKEN"]
    return cfg.get("access_token", "").strip()


def get_advertiser_id(cfg, cli_id):
    if cli_id:
        return str(cli_id)
    return str(cfg.get("advertiser_id", "")).strip()


# ---------------------------------------------------------------- HTTP 封装

def get_base_url(cfg, cli_base_url):
    """base URL 优先级：--base-url > TIKTOK_BASE_URL > config.base_url > 官方默认。"""
    if cli_base_url:
        return cli_base_url.rstrip("/")
    env = os.environ.get("TIKTOK_BASE_URL")
    if env:
        return env.rstrip("/")
    if cfg.get("base_url"):
        return str(cfg["base_url"]).rstrip("/")
    return BASE_URL


def api_request(method, path, params=None, body=None, token=None, timeout=60, retries=3, base_url=None):
    """调用 TikTok Marketing API。code==0 视为成功。"""
    params = dict(params or {})
    if token:
        params["access_token"] = token
    url = (base_url or BASE_URL) + path
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Access-Token"] = token

    last_err = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("code", 0) == 0:
                return payload
            code = payload.get("code")
            msg = payload.get("message", "")
            # 仅对限流 / 服务端错误退避重试；业务错误（如 60600 被引用）不重试
            retryable = code in (40100, 40101, 40200) or (
                50000 <= int(code or -1) < 60000)
            if retryable:
                last_err = f"code={code} message={msg}"
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 30))
                    continue
            return payload  # 业务错误直接返回，由上层分类
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(min(2 ** attempt, 30))
                continue
            return {"code": e.code, "message": last_err, "request_id": "", "http_error": True}
        except urllib.error.URLError as e:
            last_err = f"network error: {e.reason}"
            if attempt < retries:
                time.sleep(min(2 ** attempt, 30))
                continue
            return {"code": -1, "message": last_err, "request_id": "", "http_error": True}
    return {"code": -1, "message": last_err or "unknown", "request_id": "", "http_error": True}


def parse_time(value):
    """兼容 'YYYY-MM-DD HH:MM:SS' 与 ISO 'YYYY-MM-DDTHH:MM:SS'。失败返回 None。"""
    if not value:
        return None
    text = str(value).strip()
    if "." in text:
        text = text.split(".")[0]  # 去掉毫秒/微秒
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
                "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- 数据拉取

def fetch_all_ads(advertiser_id, token, fields, limit=0, page_size=100, max_pages=200, api_sleep=1.0):
    ads, page = [], 1
    while page <= max_pages:
        resp = api_request("GET", "/ad/get/",
                           params={"advertiser_id": advertiser_id, "page": page,
                                   "page_size": page_size, "fields": json.dumps(fields)},
                           token=token)
        if resp.get("code", 0) != 0:
            raise RuntimeError(f"ad/get 失败: {resp}")
        data = resp.get("data", {}) or {}
        batch = data.get("list") or []
        ads.extend(batch)
        if limit and len(ads) >= limit:
            return ads[:limit]
        if not batch or len(batch) < page_size:
            break
        page += 1
        time.sleep(api_sleep)
    return ads


def fetch_creatives_for_ads(advertiser_id, token, ad_ids, api_sleep=1.0):
    """返回 [{creative_id, ad_id, video_id}]。优先按 ad_ids 过滤，失败则全量分页兜底。"""
    fields = ["creative_id", "ad_id", "video_id"]
    out, chunks = [], [ad_ids[i:i + 100] for i in range(0, len(ad_ids), 100)]
    filtering_ok = True
    for chunk in chunks:
        resp = api_request("GET", "/creative/get/",
                           params={"advertiser_id": advertiser_id,
                                   "filtering": json.dumps({"ad_ids": chunk}),
                                   "page": 1, "page_size": 100,
                                   "fields": json.dumps(fields)},
                           token=token)
        if resp.get("code", 0) != 0:
            filtering_ok = False
            break
        data = resp.get("data", {}) or {}
        out.extend(data.get("list") or [])
        total = data.get("page_info", {}).get("total_number", len(out))
        page = 2
        while len(out) < total and page <= 100:
            time.sleep(api_sleep)
            resp2 = api_request("GET", "/creative/get/",
                                params={"advertiser_id": advertiser_id,
                                        "filtering": json.dumps({"ad_ids": chunk}),
                                        "page": page, "page_size": 100,
                                        "fields": json.dumps(fields)},
                                token=token)
            if resp2.get("code", 0) != 0:
                break
            out.extend((resp2.get("data", {}) or {}).get("list") or [])
            page += 1
        time.sleep(api_sleep)
    if filtering_ok:
        return out
    # 兜底：全量分页 + 客户端过滤
    log("[warn] creative/get 按 ad_ids 过滤失败，改用全量分页兜底（较慢）")
    out, page = [], 1
    while page <= 200:
        resp = api_request("GET", "/creative/get/",
                           params={"advertiser_id": advertiser_id, "page": page,
                                   "page_size": 100, "fields": json.dumps(fields)},
                           token=token)
        if resp.get("code", 0) != 0:
            break
        data = resp.get("data", {}) or {}
        batch = data.get("list") or []
        out.extend([c for c in batch if str(c.get("ad_id")) in set(ad_ids)])
        if len(batch) < 100:
            break
        page += 1
        time.sleep(api_sleep)
    return out


def fetch_video_names(advertiser_id, token, video_ids, api_sleep=1.0):
    """尽力获取视频名称用于报告；失败不影响主流程。"""
    names = {}
    for i in range(0, len(video_ids), 60):
        chunk = video_ids[i:i + 60]
        resp = api_request("GET", "/file/video/ad/info/",
                           params={"advertiser_id": advertiser_id, "video_ids": json.dumps(chunk)},
                           token=token)
        if resp.get("code", 0) == 0:
            for v in (resp.get("data", {}).get("list") or resp.get("data", {}).get("videos") or []):
                if isinstance(v, dict):
                    vid = v.get("video_id") or v.get("id")
                    if vid:
                        names[str(vid)] = v.get("name") or v.get("video_name") or ""
        time.sleep(api_sleep)
    return names


# ---------------------------------------------------------------- 判定逻辑

def classify_ads(ads, stuck_hours, include_frozen=False, now=None):
    """把广告分成 rejected / stuck_audit 两类候选，返回 (rejected_ads, stuck_ads)。"""
    now = now or datetime.now()
    cutoff = now - timedelta(hours=stuck_hours)
    rejected, stuck = [], []
    for ad in ads:
        op = str(ad.get("operation_status") or "").upper()
        secondary = str(ad.get("secondary_status") or "").upper()
        primary = str(ad.get("primary_status") or "").upper()
        combined = op + "|" + secondary + "|" + primary
        created = parse_time(ad.get("create_time"))
        if op == "REJECT" or any(m.upper() in combined for m in REJECTED_MARKERS):
            rejected.append(ad)
        elif (op == "AUDIT" or "AUDIT" in secondary or any(m.upper() in secondary for m in AUDIT_MARKERS)):
            if created and created < cutoff:
                stuck.append(ad)
        elif include_frozen and op == "FROZEN":
            rejected.append(ad)
    return rejected, stuck


# ---------------------------------------------------------------- 删除

def classify_delete_error(resp):
    """返回 (ok, action, reason)。ok=False 表示未删除。"""
    code = str(resp.get("code", ""))
    msg = str(resp.get("message", ""))
    if resp.get("http_error"):
        return False, "FAILED", f"HTTP/网络错误 code={code} {msg}"
    if code in IN_USE_CODES or any(k in msg.lower() for k in IN_USE_KEYWORDS):
        return False, "SKIPPED_IN_USE", f"被广告引用 ({code} {msg})"
    if code in NOT_FOUND_CODES or any(k in msg.lower() for k in NOT_FOUND_KEYWORDS):
        return False, "SKIPPED_NOT_FOUND", f"素材不存在 ({code} {msg})"
    return False, "FAILED", f"code={code} {msg}"


def delete_one(advertiser_id, token, vid):
    """删除单个视频。返回 (deleted:bool, action, reason)。"""
    resp = api_request("DELETE", "/file/video/ad/delete/",
                       body={"advertiser_id": advertiser_id, "video_ids": [vid]},
                       token=token)
    if resp.get("http_error") and resp.get("code") in (405, 400, -1):
        resp = api_request("POST", "/file/video/ad/delete/",
                           body={"advertiser_id": advertiser_id, "video_ids": [vid]},
                           token=token)
    if resp.get("code", 0) == 0:
        return True, "DELETED", ""
    return classify_delete_error(resp)


def delete_videos(advertiser_id, token, video_ids, batch_size=50, sleep_seconds=3.0):
    """分批删除。返回 {video_id: (deleted:bool, action, reason)}。"""
    results = {}
    for i in range(0, len(video_ids), batch_size):
        batch = video_ids[i:i + batch_size]
        resp = api_request("DELETE", "/file/video/ad/delete/",
                           body={"advertiser_id": advertiser_id, "video_ids": batch},
                           token=token)
        if resp.get("http_error") and resp.get("code") in (405, 400, -1):
            # 个别网关不支持 DELETE body，用 POST 兜底重试一次
            resp = api_request("POST", "/file/video/ad/delete/",
                               body={"advertiser_id": advertiser_id, "video_ids": batch},
                               token=token)
        if resp.get("code", 0) == 0:
            for vid in batch:
                results[vid] = (True, "DELETED", "")
        else:
            msg = resp.get("message", "")
            # 平台可能返回逐条失败明细
            failed_ids = None
            data = resp.get("data", {}) or {}
            if isinstance(data, dict):
                failed_ids = data.get("video_id") or data.get("failed_video_ids") or data.get("video_ids")
            ok, action, reason = classify_delete_error(resp)
            if (not failed_ids) and action == "SKIPPED_IN_USE" and len(batch) > 1:
                # 平台整批报"被引用"且无逐条明细 → 逐条重试，精确定位可删与不可删
                log(f"[warn] 批次整批被拒（{reason}），逐条重试以精确定位…")
                for vid in batch:
                    d, a, r = delete_one(advertiser_id, token, vid)
                    results[vid] = (d, a, r)
                    time.sleep(sleep_seconds)
            elif failed_ids:
                failed_set = {str(x) for x in failed_ids}
                for vid in batch:
                    if str(vid) in failed_set:
                        results[vid] = (False, action, reason)
                    else:
                        results[vid] = (True, "DELETED", "")
            else:
                for vid in batch:
                    results[vid] = (False, action, reason)
        time.sleep(sleep_seconds)
    return results


# ---------------------------------------------------------------- state 与报告

def load_state(state_path):
    if state_path and Path(state_path).exists():
        with open(state_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"deleted": {}, "skipped": {}, "failed": {}}


def save_state(state_path, state):
    if state_path:
        Path(state_path).parent.mkdir(parents=True, exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)


def write_report(report_dir, prefix, rows):
    Path(report_dir).mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = Path(report_dir) / f"{prefix}_{stamp}"
    if rows:
        with open(str(base) + ".csv", "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    with open(str(base) + ".json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    return str(base)


# ---------------------------------------------------------------- 主流程

def collect_candidates(cfg, args, token, advertiser_id, mode):
    """扫描并返回候选清单。返回 (rows, candidate_ads, video_map)。"""
    stuck_hours = args.stuck_hours if args.stuck_hours is not None else int(cfg.get("stuck_hours", 24))
    include_frozen = bool(args.include_frozen or cfg.get("include_frozen", False))
    limit = args.limit or int(cfg.get("max_ads_to_process", 0) or 0)
    api_sleep = float(cfg.get("api_sleep_seconds", 1.0))

    fields = ["ad_id", "ad_name", "adgroup_id", "campaign_id", "operation_status",
              "primary_status", "secondary_status", "create_time", "modify_time", "status"]
    log(f"[1/4] 拉取广告列表（advertiser_id={advertiser_id}，limit={limit or '不限'}）…")
    ads = fetch_all_ads(advertiser_id, token, fields, limit=limit, api_sleep=api_sleep)
    log(f"      共 {len(ads)} 条广告")
    rejected, stuck = classify_ads(ads, stuck_hours, include_frozen=include_frozen)
    log(f"[2/4] 判定卡审：拒审 {len(rejected)} 条，审核超时(>{stuck_hours}h) {len(stuck)} 条")
    candidate_ads = rejected + stuck
    if not candidate_ads:
        log("      无卡审广告，结束")
        return [], [], {}

    reasons = {}
    for ad in rejected:
        reasons[str(ad.get("ad_id"))] = "REJECTED"
    for ad in stuck:
        reasons[str(ad.get("ad_id"))] = "STUCK_AUDIT"

    log(f"[3/4] 查询候选广告引用的视频（creative/get）…")
    ad_ids = [str(ad.get("ad_id")) for ad in candidate_ads]
    creatives = fetch_creatives_for_ads(advertiser_id, token, ad_ids, api_sleep=api_sleep)
    video_map = {}  # video_id -> [ad_id, ...]
    for c in creatives:
        vid = str(c.get("video_id") or "").strip()
        aid = str(c.get("ad_id") or "").strip()
        if vid and aid and aid in reasons:
            video_map.setdefault(vid, []).append(aid)
    log(f"      涉及视频 {len(video_map)} 个")
    if not video_map:
        return [], candidate_ads, {}

    log(f"[4/4] 补充视频名称（尽力而为）…")
    names = fetch_video_names(advertiser_id, token, list(video_map.keys()), api_sleep=api_sleep)
    ad_name = {str(a.get("ad_id")): a.get("ad_name", "") for a in candidate_ads}

    state = load_state(args.state_dir and str(Path(args.state_dir) / "processed.json"))
    rows = []
    for vid, aids in video_map.items():
        status = "ALREADY_DELETED" if vid in state.get("deleted", {}) else "CANDIDATE"
        rows.append({
            "video_id": vid,
            "video_name": names.get(vid, ""),
            "reason": "/".join(sorted({reasons.get(a, "") for a in aids})),
            "referencing_ad_ids": ",".join(sorted(set(aids))),
            "referencing_ad_names": " | ".join(ad_name.get(a, "") for a in sorted(set(aids))),
            "status": status,
            "action": "",
            "skipped_reason": "",
        })
    return rows, candidate_ads, video_map


def cmd_scan(cfg, args, token, advertiser_id):
    rows, _, _ = collect_candidates(cfg, args, token, advertiser_id, "scan")
    report_dir = args.report_dir or cfg.get("report_dir") or str(DEFAULT_CONFIG_DIR / "reports")
    base = write_report(report_dir, "scan", rows)
    candidates = [r for r in rows if r["status"] == "CANDIDATE"]
    log(f"\n扫描完成：候选视频 {len(candidates)} 个（另有已删除 {len(rows) - len(candidates)} 个不重复处理）")
    log(f"报告：{base}.csv / {base}.json")
    log("未执行任何删除。确认后用 `clean --confirm` 执行。")


def cmd_clean(cfg, args, token, advertiser_id):
    auto_delete = bool(cfg.get("auto_delete", False))
    if not args.confirm and not auto_delete:
        log("拒绝执行：clean 需要 --confirm，或在配置中设置 auto_delete: true（先看 scan 报告再删）")
        sys.exit(2)
    rows, _, video_map = collect_candidates(cfg, args, token, advertiser_id, "clean")
    to_delete = [r["video_id"] for r in rows if r["status"] == "CANDIDATE"]
    if not to_delete:
        log("无待删除视频，结束")
        return

    if args.dry_run:
        log(f"[dry-run] 将删除 {len(to_delete)} 个视频，未实际执行")
        for r in rows:
            if r["status"] == "CANDIDATE":
                r["action"] = "WOULD_DELETE"
        report_dir = args.report_dir or cfg.get("report_dir") or str(DEFAULT_CONFIG_DIR / "reports")
        base = write_report(report_dir, "clean_dryrun", rows)
        log(f"演练报告：{base}.csv")
        return

    batch_size = args.batch_size or int(cfg.get("batch_size", 50))
    sleep_seconds = float(args.sleep_seconds if args.sleep_seconds is not None else cfg.get("sleep_seconds", 3.0))
    log(f"开始删除 {len(to_delete)} 个视频（每批 {batch_size}，批间 {sleep_seconds}s）…")
    results = delete_videos(advertiser_id, token, to_delete,
                            batch_size=batch_size, sleep_seconds=sleep_seconds)

    state_path = Path(args.state_dir or cfg.get("state_dir") or str(DEFAULT_CONFIG_DIR / "state")) / "processed.json"
    state = load_state(state_path)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for r in rows:
        if r["status"] != "CANDIDATE":
            continue
        vid = r["video_id"]
        deleted, action, reason = results.get(vid, (False, "FAILED", "无返回结果"))
        r["action"] = action
        r["skipped_reason"] = reason
        if deleted:
            state["deleted"][vid] = stamp
        elif action.startswith("SKIPPED"):
            state["skipped"][vid] = stamp
        else:
            state["failed"][vid] = stamp
    save_state(state_path, state)

    report_dir = args.report_dir or cfg.get("report_dir") or str(DEFAULT_CONFIG_DIR / "reports")
    base = write_report(report_dir, "clean", rows)
    n_ok = sum(1 for r in rows if r["action"] == "DELETED")
    n_in_use = sum(1 for r in rows if r["action"] == "SKIPPED_IN_USE")
    n_nf = sum(1 for r in rows if r["action"] == "SKIPPED_NOT_FOUND")
    n_fail = sum(1 for r in rows if r["action"] == "FAILED")
    log(f"\n删除完成：成功 {n_ok}，被引用跳过 {n_in_use}，已不存在 {n_nf}，失败 {n_fail}")
    log(f"报告：{base}.csv / {base}.json；state：{state_path}")


def cmd_doctor(cfg, args, token, advertiser_id):
    log(f"广告主 ID：{advertiser_id}")
    if not token:
        log("[error] 未配置 Access Token（config.json / TIKTOK_ACCESS_TOKEN / --token）")
        sys.exit(2)
    resp = api_request("GET", "/ad/get/",
                       params={"advertiser_id": advertiser_id, "page": 1, "page_size": 1,
                               "fields": json.dumps(["ad_id"])},
                       token=token)
    if resp.get("code", 0) == 0:
        log("Token 校验：OK")
    else:
        log(f"Token 校验失败：code={resp.get('code')} message={resp.get('message')}")
        sys.exit(2)
    fields = ["ad_id", "operation_status", "secondary_status", "create_time"]
    ads = fetch_all_ads(advertiser_id, token, fields, limit=0, api_sleep=float(cfg.get("api_sleep_seconds", 1.0)))
    rejected, stuck = classify_ads(ads, int(cfg.get("stuck_hours", 24)), include_frozen=bool(cfg.get("include_frozen", False)))
    log(f"广告总数 {len(ads)}；拒审 {len(rejected)}；审核中超时 {len(stuck)}")


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="配置文件路径（默认 ~/.workbuddy/tiktok-cleaner/config.json）")
    common.add_argument("--token", help="Access Token（优先于配置文件）")
    common.add_argument("--advertiser-id", help="广告主 ID（覆盖配置）")
    common.add_argument("--base-url", help="API 基地址覆盖（默认官方 business-api.tiktok.com；测试/演练可指向本地 mock）")
    common.add_argument("--stuck-hours", type=int, help="审核中超时阈值（小时，默认 24）")
    common.add_argument("--limit", type=int, help="最多处理 N 条广告（试运行用）")
    common.add_argument("--include-frozen", action="store_true", help="把 FROZEN（封禁）广告也算卡审")
    common.add_argument("--report-dir", help="报告输出目录")
    common.add_argument("--state-dir", help="state 目录")
    common.add_argument("--confirm", action="store_true", help="确认执行删除（clean 模式）")
    common.add_argument("--dry-run", action="store_true", help="clean 模式只演练不删除")
    common.add_argument("--batch-size", type=int, help="每批删除数量（默认 50）")
    common.add_argument("--sleep-seconds", type=float, help="批间休眠秒数（默认 3）")

    parser = argparse.ArgumentParser(description="TikTok 卡审视频自动清理（API 路径）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", parents=[common], help="扫描卡审视频，只出报告")
    sub.add_parser("clean", parents=[common], help="删除卡审视频（需 --confirm）")
    sub.add_parser("doctor", parents=[common], help="校验 Token 并预览卡审广告数量")
    args = parser.parse_args()

    cfg = load_config(args.config)
    token = get_token(cfg, args.token)
    advertiser_id = get_advertiser_id(cfg, args.advertiser_id)
    if not advertiser_id:
        log("[error] 缺少 advertiser_id（配置文件或 --advertiser-id）")
        sys.exit(2)

    # base URL 覆盖（--base-url > TIKTOK_BASE_URL > config.base_url > 官方默认）
    base_url = get_base_url(cfg, args.base_url)
    if base_url != BASE_URL:
        log(f"[info] API 基地址：{base_url}（非官方生产环境）")
    globals()["BASE_URL"] = base_url

    if args.cmd == "scan":
        cmd_scan(cfg, args, token, advertiser_id)
    elif args.cmd == "clean":
        cmd_clean(cfg, args, token, advertiser_id)
    elif args.cmd == "doctor":
        cmd_doctor(cfg, args, token, advertiser_id)


if __name__ == "__main__":
    main()
