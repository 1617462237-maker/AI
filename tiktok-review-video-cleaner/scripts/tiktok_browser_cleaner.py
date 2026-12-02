#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TikTok 卡审视频清理 —— 浏览器路径驱动（多账号）

无需 TikTok Marketing API Token，直接操作 ads.tiktok.com 后台。
每个账号一个独立持久化 Profile（登录态各自隔离），首次 init 登录后即可反复复用。

安全铁律（与 API 路径一致，写死在代码里）：
  1. 只删除「视频素材」，绝不触碰广告 / 广告组 / 广告系列的任何开关或删除按钮。
  2. 只有两种候选：明确拒审（Disapproved/Rejected/未通过）与审核中超时。
     正常投放、暂停、审核中未超时的一律不动。
  3. 删除前检查素材引用：UI 显示「Used in N」且 N>=1 → 跳过；
     无法获取引用信息 → 跳过并报告，需人工确认。
  4. scan 默认只出报告；clean 必须带 --confirm 才执行删除。
  5. 删除前对确认弹窗截图留证；删除后刷新验证素材消失，否则记 FAILED。
  6. state 文件幂等去重，重复运行不会二次删除。

用法（用已装 Playwright 的 Python 执行）：
  python tiktok_browser_cleaner.py init                       # 有头窗口逐个登录所有未登录账号
  python tiktok_browser_cleaner.py scan                       # 扫描所有账号，只出报告
  python tiktok_browser_cleaner.py scan --account 账号1        # 只扫描某个账号
  python tiktok_browser_cleaner.py clean --account 账号1 --confirm   # 删除某账号卡审视频
  python tiktok_browser_cleaner.py status                     # 查看各账号登录状态

依赖：pip install playwright && playwright install chromium
"""

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except ImportError:  # pragma: no cover
    sys.stderr.write("[error] 未安装 playwright：请在已装 Playwright 的 Python 环境执行本脚本\n")
    sys.exit(3)

# ---------------------------------------------------------------- 常量
HOME = Path.home()
BASE_DIR = HOME / ".workbuddy" / "tiktok-cleaner"
DEFAULT_ACCOUNTS = BASE_DIR / "accounts.json"
DEFAULT_PROFILES_DIR = BASE_DIR / "profiles"
DEFAULT_REPORTS_DIR = BASE_DIR / "reports"
DEFAULT_SHOTS_DIR = BASE_DIR / "screenshots"
DEFAULT_STATE_FILE = BASE_DIR / "state" / "browser_processed.json"

CAMPAIGN_URL = "https://ads.tiktok.com/i18n/manage/campaign?aadvid={aid}"
CREATIVE_URL = "https://ads.tiktok.com/i18n/manage/creative?aadvid={aid}"


def campaign_url(base, aid):
    return f"{base}/i18n/manage/campaign?aadvid={aid}"


def creative_url(base, aid):
    return f"{base}/i18n/manage/creative?aadvid={aid}"

# 状态文本标记（大小写不敏感）
# 注意顺序：classify_row 先查 REJECTED 再查 AUDITING。
# 「审核问题」是 TikTok 中文界面对拒审/存在审核问题的创意显示的标记（英文对应 Disapproved），
# 属于违规素材清理目标；「审核中」才是仍在审核。
REJECTED_MARKERS = ["disapproved", "rejected", "未通过", "拒审", "审核未通过", "不通过", "审核问题"]
AUDIT_MARKERS = ["in review", "auditing", "under review", "审核中", "正在审核"]
ACTIVE_MARKERS = ["active", "delivering", "投放中", "正常", "已投放"]
PAUSED_MARKERS = ["paused", "暂停", "已暂停"]
DRAFT_MARKERS = ["draft", "草稿"]

LOGIN_MARKERS = ["log in", "登录", "sign in", "sign up"]

# 已进入广告后台的页面特征（中英文界面都要覆盖）
BACKEND_MARKERS = ["campaign", "ad group", "delivery status", "status",
                   "广告管理平台", "广告组", "投放状态", "广告系列"]
DELETE_CONFIRM_MARKERS = ["delete", "删除"]
CANCEL_MARKERS = ["cancel", "取消", "close", "关闭"]

# 每批删除数量上限与批间休息（避免风控）
BATCH_SIZE = 50
SLEEP_SECONDS = 3.0


# ---------------------------------------------------------------- 基础工具
def now_str():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_accounts(path=None):
    p = Path(path) if path else DEFAULT_ACCOUNTS
    data = load_json(p, {"accounts": []})
    return data.get("accounts", []), p


def save_accounts(path, accounts):
    save_json(path, {"accounts": accounts})


def select_accounts(accounts, name):
    if name:
        for a in accounts:
            if a.get("name") == name or a.get("advertiser_id") == name:
                return [a]
        log(f"[error] 未找到账号「{name}」，可用账号：{', '.join(a.get('name','?') for a in accounts)}")
        return []
    return accounts


def load_state(path=None):
    p = Path(path) if path else DEFAULT_STATE_FILE
    st = load_json(p, {})
    st.setdefault("deleted", {})
    st.setdefault("skipped", {})
    return st, p


def save_state(p, st):
    save_json(p, st)


# ---------------------------------------------------------------- 浏览器会话
def launch_context(pw, profile_dir, headless):
    """启动该账号的持久化浏览器上下文（复用登录态）。"""
    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    ctx = pw.chromium.launch_persistent_context(
        str(profile_dir),
        headless=headless,
        viewport={"width": 1680, "height": 1000},
        locale="en-US",
        args=["--disable-blink-features=AutomationControlled"],
    )
    return ctx


def wait_login_check(page, timeout_ms=120000):
    """
    打开 campaign 页后判断登录态。
    返回 (ok, url)：ok=True 表示已进入广告后台；False 表示需要登录。
    以页面内容特征判断，不依赖域名（便于本地 mock 演练）。
    """
    deadline = time.time() + timeout_ms / 1000
    while time.time() < deadline:
        url = page.url
        body = ""
        try:
            body = page.evaluate(
                "() => (document.body ? document.body.innerText.slice(0, 4000) : '')"
            ) or ""
        except Exception:
            pass
        low = body.lower()
        on_login = "login" in url.lower() or any(k in low for k in LOGIN_MARKERS)
        # 已进入后台：出现广告后台特征文本（中英文界面都认）
        if not on_login and any(k in low for k in BACKEND_MARKERS):
            return True, url
        page.wait_for_timeout(3000)
    return False, page.url


# TikTok 虚拟表格行提取 JS（DOM 顺序法，已用真实页面验证）
# TikTok 新版后台用 ks-virtual-table 虚拟滚动组件，单元格按「行优先」顺序排列，
# 且单元格 getBoundingClientRect().top 因 transform 定位不可靠（多为 0），
# 因此用「广告 ID」表头定位列偏移 + 数据行名称锚点（GL_ 开头）推导每行单元格数。
JS_ROWS_CORE = r"""
() => {
    const vt = document.querySelector('ks-virtual-table') || document.querySelector('[class*="KsTable"]');
    if (!vt) {
        // 兜底：老版 table 结构
        const rows = Array.from(document.querySelectorAll('table tr, [role="row"]'));
        const out = [];
        for (let i = 0; i < rows.length; i++) {
            const t = (rows[i].innerText || '').replace(/\n/g, ' | ').trim();
            if (t.length > 3) out.push({index: i, text: t});
        }
        return out;
    }
    const cells = Array.from(vt.querySelectorAll(':scope > *'))
        .map(c => (c.innerText || '').replace(/\n/g, ' ').trim());
    // 「广告 ID」表头列（中英文界面）
    const hIdx = cells.findIndex(t => /^(广告\s*ID|Ad\s+ID)$/i.test(t));
    if (hIdx < 0) return [];
    // 「名称」表头列：与数据行名称锚点（GL_ 开头）对齐，
    // 用「广告 ID - 名称」的相对偏移精确取「广告 ID」单元格
    const nameHIdx = cells.findIndex(t => /^(名称|Name)$/i.test(t));
    const delta = nameHIdx >= 0 ? (hIdx - nameHIdx) : 0;
    // 数据行名称锚点（表头之后、GL_ 开头）
    const nameIdxs = [];
    for (let i = hIdx + 1; i < cells.length; i++) {
        if (/^GL_/.test(cells[i])) nameIdxs.push(i);
    }
    const out = [];
    const pushRow = (ni, start, end) => {
        const cell = cells[ni + delta] || '';
        const adId = /^\d{10,}$/.test(cell) ? cell : '';
        out.push({index: out.length, text: cells.slice(start, end).join(' | '), adId});
    };
    if (nameIdxs.length >= 2) {
        // 每行单元格数 = 相邻名称锚点索引差
        const rowLen = nameIdxs[1] - nameIdxs[0];
        for (const ni of nameIdxs) {
            const start = ni - ((ni - hIdx) % rowLen);
            pushRow(ni, start, start + rowLen);
        }
    } else if (nameIdxs.length === 1) {
        // 只有一行数据：扩大窗口覆盖整行（前后各 25 格，信息完整即可）
        const ni = nameIdxs[0];
        pushRow(ni, Math.max(0, ni - 25), ni + 25);
    }
    return out;
}
"""


def js_find_rows(page):
    """抓取 TikTok 虚拟表格（ks-virtual-table / KsTable）当前可见的数据行。"""
    return page.evaluate(JS_ROWS_CORE)


def js_collect_rows(page, max_scrolls=40, step=700):
    """滚动收集虚拟表格全部数据行（去重）。

    虚拟表格只渲染可见行，滚动容器逐步下移，每轮抓当前可见行，
    按行文本前 120 字去重，直到滚不动为止。
    """
    return page.evaluate(
        r"""
        async (args) => {
            const maxScrolls = args.maxScrolls;
            const step = args.step;
            const vt = document.querySelector('ks-virtual-table') || document.querySelector('[class*="KsTable"]');
            if (!vt) return [];
            // 定位滚动容器：vt 内部含 scroll 的元素，否则向上找 overflow auto/scroll 容器
            let scroller = vt.querySelector('[class*="scroll"]');
            if (!scroller) {
                let el = vt;
                while (el && el !== document.body) {
                    const o = getComputedStyle(el).overflowY;
                    if (o === 'auto' || o === 'scroll') { scroller = el; break; }
                    el = el.parentElement;
                }
            }
            if (!scroller) scroller = vt;
            const seen = new Set();
            const rows = [];
            let lastTop = -1;
            for (let i = 0; i < maxScrolls; i++) {
                // 抓当前可见行（DOM 顺序法，与 JS_ROWS_CORE 相同逻辑）
                const cells = Array.from(vt.querySelectorAll(':scope > *'))
                    .map(c => (c.innerText || '').replace(/\n/g, ' ').trim());
                const hIdx = cells.findIndex(t => /^(广告\s*ID|Ad\s+ID)$/i.test(t));
                if (hIdx >= 0) {
                    const nameHIdx = cells.findIndex(t => /^(名称|Name)$/i.test(t));
                    const delta = nameHIdx >= 0 ? (hIdx - nameHIdx) : 0;
                    const nameIdxs = [];
                    for (let j = hIdx + 1; j < cells.length; j++) {
                        if (/^GL_/.test(cells[j])) nameIdxs.push(j);
                    }
                    const push = (text, adId) => {
                        const key = text.slice(0, 120);
                        if (text.length > 5 && !seen.has(key)) {
                            seen.add(key);
                            rows.push({index: rows.length, text, adId: adId || ''});
                        }
                    };
                    const pushRow = (ni, start, end) => {
                        const cell = cells[ni + delta] || '';
                        const adId = /^\d{10,}$/.test(cell) ? cell : '';
                        push(cells.slice(start, end).join(' | '), adId);
                    };
                    if (nameIdxs.length >= 2) {
                        const rowLen = nameIdxs[1] - nameIdxs[0];
                        for (const ni of nameIdxs) {
                            const start = ni - ((ni - hIdx) % rowLen);
                            pushRow(ni, start, start + rowLen);
                        }
                    } else if (nameIdxs.length === 1) {
                        const ni = nameIdxs[0];
                        pushRow(ni, Math.max(0, ni - 25), ni + 25);
                    }
                }
                // 滚动
                const before = scroller.scrollTop;
                scroller.scrollTop += step;
                await new Promise(r => setTimeout(r, 650));  // 等虚拟表格渲染新行
                const after = scroller.scrollTop;
                if (after === before || after === lastTop) break;  // 滚不动了
                lastTop = before;
            }
            return rows;
        }
        """,
        {"maxScrolls": max_scrolls, "step": step},
    )


def classify_row(row_text):
    """根据行文本判定状态。返回 (status, detail)。"""
    low = row_text.lower()
    for m in REJECTED_MARKERS:
        if m in low:
            return "REJECTED", m
    for m in AUDIT_MARKERS:
        if m in low:
            return "AUDITING", m
    for m in PAUSED_MARKERS:
        if m in low:
            return "PAUSED", m
    for m in ACTIVE_MARKERS:
        if m in low:
            return "ACTIVE", m
    for m in DRAFT_MARKERS:
        if m in low:
            return "DRAFT", m
    return "UNKNOWN", ""


def extract_ad_id(text, ad_id_hint=""):
    """从行文本里尽力解析广告 ID。

    优先级：JS 按列精确取的 adId > URL 里 /ad/xxx > 「广告 ID」字段（中文界面）
    > 「Ad ID」字段（英文界面）> 行内最后一个 15~20 位纯数字（广告 ID 排在广告组 ID 之后）。
    """
    if ad_id_hint and re.fullmatch(r"\d{10,}", ad_id_hint or ""):
        return ad_id_hint
    m = re.search(r"/ad(?:vertise)?/(\d{10,})", text)
    if m:
        return m.group(1)
    # 中文界面列名「广告 ID」（注意区分大小写，「广告组id」的小写 id 不会误匹配）
    m = re.search(r"广告\s*ID[^\d]{0,15}(\d{10,})", text)
    if m:
        return m.group(1)
    m = re.search(r"\bAd\s+ID\b[^\d]{0,15}(\d{10,})", text, re.IGNORECASE)
    if m:
        return m.group(1)
    nums = re.findall(r"\b(\d{15,20})\b", text)
    if nums:
        return nums[-1]
    return ""


# ---------------------------------------------------------------- 扫描
def scan_one_account(pw, acc, headless=True, stuck_hours=24, base_url="https://ads.tiktok.com"):
    """
    扫描单个账号。返回 (rows, screenshots)。
    rows: [{ad_id, name, status, reason, row_text}]
    """
    profile = acc.get("profile") or str(DEFAULT_PROFILES_DIR / re.sub(r"\W+", "_", acc["name"]))
    aid = acc.get("advertiser_id", "")
    ctx = launch_context(pw, profile, headless=headless)
    rows, shots = [], []
    try:
        page = ctx.new_page()
        # 直接打开「广告」层（creative）列表页，带 aadvid 定位广告组。
        page.goto(creative_url(base_url, aid), wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(6000)  # SPA 渲染等待
        ok, url = wait_login_check(page, timeout_ms=30000)
        shot_dir = DEFAULT_SHOTS_DIR / acc.get("name", "unknown")
        shot_dir.mkdir(parents=True, exist_ok=True)
        shot = str(shot_dir / f"scan_{now_str()}.png")
        try:
            page.screenshot(path=shot, full_page=True)
            shots.append(shot)
        except Exception:
            pass
        if not ok:
            log(f"  [warn] {acc['name']} 未登录或页面未加载出后台（{url}），截图：{shot}")
            return [{"ad_id": "", "name": "LOGIN_REQUIRED", "status": "UNKNOWN",
                     "reason": "未登录", "row_text": ""}], shots
        # 广告组定位核对：TikTok 靠 URL 里 aadvid 参数切换广告组。
        # 若打开后 URL 里的实际 aadvid 与登记不符，说明登录态无权访问该广告组（或链接失效），
        # 此时绝不把别的广告组的数据当成这个的，直接报告“无法定位”并跳过。
        m_url = re.search(r"aadvid=(\d+)", url)
        if aid and m_url and m_url.group(1) != aid:
            log(f"  [warn] {acc['name']} 广告组定位失败：目标 aadvid={aid}，实际打开 {m_url.group(1)}"
                f"（登录态无权访问该广告组，或登记链接已失效）")
            return [{"ad_id": "", "name": "GROUP_NOT_FOUND", "status": "UNKNOWN",
                     "reason": f"无法定位广告组（登记 {aid}，实际 {m_url.group(1)}）",
                     "row_text": ""}], shots
        # 兜底：若 TikTok 把 creative 链接重定向回了 campaign 层，
        # 点击「广告」页签（中英文界面都认，DIV/SPAN 亦可点）。
        if "/manage/creative" not in page.url:
            clicked = page.evaluate(
                """() => {
                    const els = Array.from(document.querySelectorAll('a,button,div,span,li'));
                    const t = els.find(e => /^(ads|广告)$/i.test((e.innerText||'').trim()) &&
                                           e.children.length <= 1);
                    if (t) { t.click(); return true; }
                    return false;
                }"""
            )
            if clicked:
                page.wait_for_timeout(6000)
            else:
                log(f"  [warn] {acc['name']} 未找到「广告」页签，按当前页面扫描")
        # 滚动收集虚拟表格全部数据行（只认含 10 位以上数字的数据行，
        # 过滤表头、顶部横幅「N 个存在广告审核问题」、菜单等非数据行）
        seen = set()
        for r in js_collect_rows(page):
            text = r["text"]
            if not re.search(r"\d{10,}", text):
                continue
            status, marker = classify_row(text)
            if status not in ("REJECTED", "AUDITING"):
                continue
            key = text[:120]
            if key in seen:
                continue
            seen.add(key)
            ad_id = extract_ad_id(text, r.get("adId", ""))
            if status == "AUDITING":
                rows.append({"ad_id": ad_id, "name": text[:80], "status": status,
                             "reason": f"审核中（超时阈值 {stuck_hours}h，UI 无法读取创建时间，需人工确认）",
                             "row_text": text})
            else:
                rows.append({"ad_id": ad_id, "name": text[:80], "status": status,
                             "reason": f"拒审（命中标记: {marker}）", "row_text": text})
    finally:
        ctx.close()
    return rows, shots


def cmd_scan(args):
    accounts, path = load_accounts(args.accounts)
    targets = select_accounts(accounts, args.account)
    if not targets:
        sys.exit(2)
    all_rows = []
    with sync_playwright() as pw:
        for acc in targets:
            log(f"扫描账号「{acc.get('name')}」(aadvid={acc.get('advertiser_id')}) ...")
            rows, _ = scan_one_account(pw, acc, headless=not args.visible,
                                       stuck_hours=args.stuck_hours, base_url=args.base_url)
            for r in rows:
                r["account"] = acc.get("name", "")
            all_rows.extend(rows)
            n_rej = sum(1 for r in rows if r["status"] == "REJECTED")
            n_aud = sum(1 for r in rows if r["status"] == "AUDITING")
            log(f"  -> 拒审 {n_rej} 条，审核中 {n_aud} 条")
    # 报告
    report_dir = Path(args.report_dir) if args.report_dir else DEFAULT_REPORTS_DIR
    report_dir.mkdir(parents=True, exist_ok=True)
    base = str(report_dir / f"browser_scan_{now_str()}")
    rows_for_csv = [{"account": r["account"], "ad_id": r["ad_id"], "name": r["name"],
                     "status": r["status"], "reason": r["reason"]} for r in all_rows]
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["account", "ad_id", "name", "status", "reason"])
        w.writeheader()
        w.writerows(rows_for_csv)
    save_json(base + ".json", all_rows)
    log(f"报告已写入：{base}.csv / {base}.json")
    log(f"共发现 {len(all_rows)} 条候选（拒审 {sum(1 for r in all_rows if r['status']=='REJECTED')}，"
        f"审核中 {sum(1 for r in all_rows if r['status']=='AUDITING')}）")


# ---------------------------------------------------------------- 素材库删除
def creative_search(page, keyword, timeout_ms=8000):
    """在素材库页搜索关键字（文本兜底），返回是否执行了搜索。调用前需已打开素材库页。"""
    page.wait_for_timeout(3500)
    try:
        inp = page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('input'));
                const t = els.find(e => /search|搜索/i.test(e.getAttribute('placeholder')||''));
                if (t) { t.value = ''; return true; }
                return false;
            }"""
        )
        if not inp:
            return False
        page.fill("input[placeholder*='earch'], input[placeholder*='搜索']", keyword)
        page.keyboard.press("Enter")
        page.wait_for_timeout(4000)
        return True
    except Exception:
        return False


def find_video_row(page, keyword):
    """在素材库页面找目标视频行，返回行文本与「Used in N」引用数（None=无法获取）。"""
    rows = js_find_rows(page)
    best = None
    for r in rows:
        if keyword and keyword.lower() in r["text"].lower():
            best = r
            break
    if best is None and rows:
        # 关键词可能被截断，退化为包含任一词
        for part in keyword.split():
            if len(part) < 3:
                continue
            for r in rows:
                if part.lower() in r["text"].lower():
                    best = r
                    break
            if best:
                break
    used = None
    if best:
        m = re.search(r"used in\s*(\d+)", best["text"], re.I)
        if m:
            used = int(m.group(1))
        m2 = re.search(r"被\s*(\d+)\s*个广告", best["text"])
        if m2:
            used = int(m2.group(1))
    return best, used


def click_delete_and_confirm(page, shot_dir):
    """点删除按钮 → 截图确认弹窗 → 点确认。返回 (ok, msg, shot)。"""
    shot = ""
    try:
        page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('button,span,div,a'));
                const t = els.find(e => /^delete$|^删除$/i.test((e.innerText||'').trim()) &&
                                        (e.tagName==='BUTTON'||e.tagName==='A'));
                if (t) { t.click(); return true; }
                return false;
            }"""
        )
        page.wait_for_timeout(3000)
        shot = str(shot_dir / f"confirm_{now_str()}.png")
        page.screenshot(path=shot)
        # 确认弹窗按钮：优先 confirm/确认 文案；其次弹窗容器内的 delete；再兜底取 DOM 末尾的 delete
        done = page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('button,a,span,div'));
                const norm = e => (e.innerText||'').trim().toLowerCase();
                // 1) 精确 confirm/确认/yes/确定
                let t = els.find(e => ['confirm','确认','yes','ok','确定'].includes(norm(e)) &&
                                      (e.tagName==='BUTTON'||e.tagName==='A'));
                if (t) { t.click(); return true; }
                // 2) 弹窗容器内的 delete/删除
                const dialogs = document.querySelectorAll(
                    '[role="dialog"], .modal, .popup, [class*="dialog"], [class*="modal"], [class*="popup"]');
                for (const d of dialogs) {
                    const btn = Array.from(d.querySelectorAll('button,a')).find(
                        e => /^(delete|删除)$/i.test(norm(e)));
                    if (btn) { btn.click(); return true; }
                }
                // 3) 兜底：DOM 末尾的 delete/删除 按钮（弹窗通常渲染在末尾）
                const dels = els.filter(e => /^(delete|删除)$/i.test(norm(e)) &&
                                      (e.tagName==='BUTTON'||e.tagName==='A'));
                if (dels.length) { dels[dels.length-1].click(); return true; }
                return false;
            }"""
        )
        return done, "已确认删除", shot
    except Exception as e:
        return False, f"删除交互失败: {e}", shot


def extract_video_name(text):
    """从广告行文本提取素材文件名（xxx.mp4/mov/avi/webm/m4v），失败返回空串。"""
    if not text:
        return ""
    m = re.search(r"([\w.\-]+\.(?:mp4|mov|avi|webm|m4v))", text, re.I)
    return m.group(1) if m else ""


def clean_one_account(pw, acc, candidates, state, state_path, headless=True, base_url="https://ads.tiktok.com"):
    """
    对单个账号的候选视频执行删除。
    candidates: scan 出的行（含 name/row_text）。
    全程只用「素材文件名」作为搜索/匹配键，绝不把广告行全文当素材名。
    """
    profile = acc.get("profile") or str(DEFAULT_PROFILES_DIR / re.sub(r"\W+", "_", acc["name"]))
    ctx = launch_context(pw, profile, headless=headless)
    results = []
    try:
        page = ctx.new_page()
        aid = acc.get("advertiser_id", "")
        page.goto(creative_url(base_url, aid), wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(5000)
        shot_dir = DEFAULT_SHOTS_DIR / acc.get("name", "unknown")
        shot_dir.mkdir(parents=True, exist_ok=True)
        for c in candidates:
            key = c.get("ad_id") or c.get("name") or c.get("row_text", "")[:60]
            if key in state["deleted"] or key in state["skipped"]:
                results.append({"key": key, "action": "ALREADY_PROCESSED",
                                "detail": state["deleted"].get(key) or state["skipped"].get(key)})
                continue
            # 提取素材文件名（广告行文本里的 xxx.mp4 部分）
            video_name = extract_video_name(c.get("name", "")) or extract_video_name(c.get("row_text", ""))
            if not video_name:
                results.append({"key": key, "action": "SKIPPED_NO_VIDEO_INFO",
                                "detail": "无法从广告行提取素材文件名"})
                state["skipped"][key] = f"{datetime.now():%Y-%m-%d %H:%M:%S} 无法提取素材名"
                save_state(state_path, state)
                continue
            creative_search(page, video_name)
            row, used = find_video_row(page, video_name)
            if row is None:
                results.append({"key": key, "action": "SKIPPED_NOT_FOUND",
                                "detail": f"素材库未找到「{video_name}」"})
                state["skipped"][key] = f"{datetime.now():%Y-%m-%d %H:%M:%S} 素材库未找到"
                save_state(state_path, state)
                continue
            if used is None:
                results.append({"key": key, "action": "SKIPPED_UNCERTAIN",
                                "detail": f"「{video_name}」UI 未显示引用信息，需人工确认，跳过"})
                state["skipped"][key] = f"{datetime.now():%Y-%m-%d %H:%M:%S} 引用信息不明"
                save_state(state_path, state)
                continue
            if used >= 1:
                results.append({"key": key, "action": "SKIPPED_IN_USE",
                                "detail": f"「{video_name}」被 {used} 个广告引用，跳过"})
                state["skipped"][key] = f"{datetime.now():%Y-%m-%d %H:%M:%S} 被 {used} 个广告引用"
                save_state(state_path, state)
                continue
            # used == 0 → 可以删除
            try:
                frag = json.dumps(video_name.lower(), ensure_ascii=False)
                page.evaluate(
                    f"""() => {{
                        const rows = Array.from(document.querySelectorAll('table tr, [role="row"]'));
                        const t = rows.find(r => (r.innerText||'').toLowerCase().includes({frag}));
                        if (!t) return false;
                        const cb = t.querySelector('input[type="checkbox"], [role="checkbox"]');
                        if (cb) {{ cb.click(); return true; }}
                        return false;
                    }}"""
                )
                page.wait_for_timeout(1500)
                ok, msg, shot = click_delete_and_confirm(page, shot_dir)
                page.wait_for_timeout(4000)
                # 验证：刷新后重搜素材名，确认消失
                page.reload()
                page.wait_for_timeout(4000)
                creative_search(page, video_name)
                row2, _ = find_video_row(page, video_name)
                if row2 is None:
                    results.append({"key": key, "action": "DELETED",
                                    "detail": f"「{video_name}」删除成功（{msg}）", "shot": shot})
                    state["deleted"][key] = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
                else:
                    results.append({"key": key, "action": "FAILED_VERIFY",
                                    "detail": f"「{video_name}」删除后素材仍在，需人工复核", "shot": shot})
                save_state(state_path, state)
            except Exception as e:
                results.append({"key": key, "action": "FAILED", "detail": str(e)})
    finally:
        ctx.close()
    return results


def cmd_clean(args):
    accounts, path = load_accounts(args.accounts)
    targets = select_accounts(accounts, args.account)
    if not targets:
        sys.exit(2)
    if not args.confirm:
        log("[error] 删除操作必须带 --confirm（安全铁律：默认只扫描不删除）")
        sys.exit(2)
    state, state_path = load_state(args.state)
    all_results = []
    with sync_playwright() as pw:
        for acc in targets:
            log(f"先扫描账号「{acc.get('name')}」...")
            rows, _ = scan_one_account(pw, acc, headless=not args.visible,
                                       stuck_hours=args.stuck_hours, base_url=args.base_url)
            candidates = [r for r in rows if r["status"] in ("REJECTED",)]
            log(f"  -> 拒审候选 {len(candidates)} 条，开始删除（审核中的默认不动）")
            res = clean_one_account(pw, acc, candidates, state, state_path,
                                    headless=not args.visible, base_url=args.base_url)
            for r in res:
                r["account"] = acc.get("name", "")
            all_results.extend(res)
    report_dir = Path(args.report_dir) if args.report_dir else DEFAULT_REPORTS_DIR
    report_dir.mkdir(parents=True, exist_ok=True)
    base = str(report_dir / f"browser_clean_{now_str()}")
    save_json(base + ".json", all_results)
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["account", "key", "action", "detail", "shot"])
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in ("account", "key", "action", "detail", "shot")} for r in all_results])
    log(f"报告已写入：{base}.csv / {base}.json")
    for r in all_results:
        log(f"  [{r.get('action')}] {r.get('account')} / {r.get('key','')[:50]} - {r.get('detail','')}")


# ---------------------------------------------------------------- 初始化登录
def cmd_init(args):
    accounts, path = load_accounts(args.accounts)
    targets = select_accounts(accounts, args.account)
    if not targets:
        sys.exit(2)
    changed = False
    with sync_playwright() as pw:
        for acc in targets:
            profile = acc.get("profile") or str(DEFAULT_PROFILES_DIR / re.sub(r"\W+", "_", acc["name"]))
            acc.setdefault("profile", profile)
            aid = acc.get("advertiser_id", "")
            log(f"打开账号「{acc.get('name')}」的有头窗口（aadvid={aid}），请在窗口内完成登录...")
            ctx = launch_context(pw, profile, headless=False)
            try:
                page = ctx.new_page()
                page.goto(campaign_url(args.base_url, aid), wait_until="domcontentloaded", timeout=90000)
                ok = False
                deadline = time.time() + args.login_timeout
                while time.time() < deadline:
                    page.wait_for_timeout(4000)
                    ok, url = wait_login_check(page, timeout_ms=8000)
                    if ok:
                        # 核对 aadvid：总账号登录后可能默认跳到某个广告组。
                        # 已登记的值绝不自动覆盖（否则子账户会互相踩）；只有登记值为空时才回填。
                        m = re.search(r"aadvid=(\d+)", url)
                        if m and m.group(1) != aid:
                            if aid:
                                log(f"  [warn] 登录后当前页面 aadvid={m.group(1)}，与登记 {aid} 不同——"
                                    f"登录态可能默认跳到总账号，已保留登记值")
                            else:
                                log(f"  登记 aadvid 为空，已回填实际值 {m.group(1)}")
                                acc["advertiser_id"] = m.group(1)
                        break
                    log("  等待登录中（窗口内扫码/输入账号即可）...")
                if ok:
                    acc["login_done"] = True
                    changed = True
                    log(f"  ✅ 账号「{acc.get('name')}」登录成功")
                else:
                    log(f"  [warn] 账号「{acc.get('name')}」在 {args.login_timeout}s 内未完成登录，可稍后重跑 init")
            finally:
                ctx.close()
    if changed:
        save_accounts(path, accounts)
        log("登录状态已保存到 accounts.json")


def cmd_status(args):
    accounts, path = load_accounts(args.accounts)
    if not accounts:
        log("accounts.json 为空，暂无登记账号")
        return
    for a in accounts:
        prof = Path(a.get("profile", ""))
        done = "已登录" if a.get("login_done") else "未登录"
        parent = f"  归属总账号={a['parent']}" if a.get("parent") else ""
        log(f"  {a.get('name','?')}  aadvid={a.get('advertiser_id','?')}  {done}  profile={prof}{parent}")


def cmd_discover(args):
    """用已登录账号的 profile 打开后台，抓取页面里所有 aadvid 链接，发现该登录态下的广告组（子账户）。

    背景：TikTok 一个登录（总账号/商务中心）下可以挂多个广告组，每个广告组有自己的 aadvid，
    切换只靠 URL 参数。已登录的总账号不需要为每个广告组重新登录——共享同一个浏览器登录态即可。
    """
    accounts, path = load_accounts(args.accounts)
    targets = select_accounts(accounts, args.account)
    if not targets:
        sys.exit(2)
    found_all = []   # [{master, master_aid, profile, ids}]
    with sync_playwright() as pw:
        for acc in targets:
            profile = acc.get("profile") or str(DEFAULT_PROFILES_DIR / re.sub(r"\W+", "_", acc["name"]))
            aid = acc.get("advertiser_id", "")
            log(f"发现「{acc.get('name')}」登录态下的广告组 ...")
            ctx = launch_context(pw, profile, headless=not args.visible)
            ids = []
            try:
                page = ctx.new_page()
                page.goto(campaign_url(args.base_url, aid), wait_until="domcontentloaded", timeout=90000)
                page.wait_for_timeout(10000)  # SPA 完整渲染等待（后台较重）
                ok, url = wait_login_check(page, timeout_ms=45000)
                if not ok:
                    log(f"  [warn] 「{acc.get('name')}」未登录或页面未加载完成（{url}），跳过；"
                        f"若已登录，可稍后重试（页面加载慢/偶发风控验证）")
                    continue
                # 尝试展开账户切换器（best-effort）：
                # TikTok 后台切换器是 CSS-Modules 哈希类名，用前缀匹配：
                #   [class*="accountSwitch"] / account-manage-wrap / advertiser_name
                # 兜底点 “Switch account / 切换账户” 类按钮
                try:
                    page.evaluate(
                        """() => {
                            const sel = document.querySelector(
                                '[class*="accountSwitch"], [class*="account-switch"], ' +
                                '.account-manage-wrap, [class*="account-manage"], ' +
                                '.advertiser_name, [class*="advertiser_name"]');
                            if (sel) { sel.click(); return true; }
                            const els = Array.from(document.querySelectorAll('div,span,button,a'));
                            const t = els.find(e => {
                                const tx = (e.innerText||'').trim();
                                return /^(switch account|switch accounts|切换账户|切换账号)$/i.test(tx) &&
                                       (e.tagName==='BUTTON' || e.tagName==='A' || e.onclick);
                            });
                            if (t) { t.click(); return true; }
                            return false;
                        }"""
                    )
                    page.wait_for_timeout(4000)
                except Exception:
                    pass
                # 抓页面里所有带 aadvid 的链接（导航/切换器里的账户入口）
                hrefs = page.evaluate(
                    """() => Array.from(document.querySelectorAll('a[href]'))
                        .map(a => a.href).filter(h => /aadvid=\\d/.test(h))""")
                for h in hrefs:
                    for m in re.findall(r"aadvid=(\d+)", h):
                        if m not in ids:
                            ids.append(m)
            finally:
                ctx.close()
            if ids:
                log(f"  ✅ 发现 {len(ids)} 个广告组：{', '.join(ids)}")
            else:
                log("  [warn] 页面里没抓到广告组链接（可能切换器没展开，或该登录下只有一个广告组）。"
                    "也可以直接把各广告组的后台链接发出来登记。")
            found_all.append({"master": acc.get("name"), "master_aid": aid,
                              "profile": profile, "ids": ids})

    if args.save:
        changed = False
        for f in found_all:
            for gid in f["ids"]:
                if not any(a.get("advertiser_id") == gid for a in accounts):
                    n = len([a for a in accounts if a.get("parent") == f["master"]]) + 1
                    accounts.append({
                        "name": f"{f['master']}-广告组{n}",
                        "advertiser_id": gid,
                        "profile": f["profile"],
                        "parent": f["master"],
                        "login_done": True,
                        "note": "自动发现：与总账号共享登录态，无需单独登录",
                    })
                    changed = True
        if changed:
            save_accounts(path, accounts)
            log("已把新发现的广告组登记进 accounts.json（共享总账号登录态）")

    report_dir = Path(args.report_dir) if args.report_dir else DEFAULT_REPORTS_DIR
    report_dir.mkdir(parents=True, exist_ok=True)
    save_json(str(report_dir / f"discover_{now_str()}.json"), {"time": now_str(), "groups": found_all})
    log(f"发现结果已写入 {report_dir / ('discover_' + now_str() + '.json')}")


# ---------------------------------------------------------------- 主入口
def build_parser():
    p = argparse.ArgumentParser(description="TikTok 卡审视频清理 - 浏览器路径（多账号）")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--accounts", help="账号登记文件路径（默认 ~/.workbuddy/tiktok-cleaner/accounts.json）")
    common.add_argument("--account", help="只处理指定账号（按 name 或 advertiser_id 匹配）")
    common.add_argument("--visible", action="store_true", help="有头模式（能看到浏览器窗口，调试用）")
    common.add_argument("--stuck-hours", type=int, default=24, help="审核中超时阈值（小时，默认 24；UI 路径仅作参考）")
    common.add_argument("--report-dir", help="报告输出目录")
    common.add_argument("--state", help="state 文件路径")
    common.add_argument("--base-url", default="https://ads.tiktok.com",
                        help="后台基地址（默认 https://ads.tiktok.com；演练可指向本地 mock）")

    sub.add_parser("init", parents=[common], help="有头窗口逐个登录账号").add_argument(
        "--login-timeout", type=int, default=300, help="每个账号等待登录秒数（默认 300）")
    sub.add_parser("scan", parents=[common], help="扫描所有（或指定）账号的卡审广告，只出报告")
    sub.add_parser("clean", parents=[common], help="删除卡审视频素材（必须 --confirm）").add_argument(
        "--confirm", action="store_true", help="确认执行删除")
    sub.add_parser("status", parents=[common], help="查看账号登记与登录状态")
    sub.add_parser("discover", parents=[common], help="用已登录账号发现其下的广告组（子账户）").add_argument(
        "--save", action="store_true", help="把发现的广告组自动登记进 accounts.json（共享总账号登录态）")
    return p


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    args = build_parser().parse_args()
    if args.cmd == "init":
        cmd_init(args)
    elif args.cmd == "scan":
        cmd_scan(args)
    elif args.cmd == "clean":
        cmd_clean(args)
    elif args.cmd == "status":
        cmd_status(args)
    elif args.cmd == "discover":
        cmd_discover(args)


if __name__ == "__main__":
    main()
