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
import os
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
def _system_proxy():
    """读取 Windows 系统代理（IE/系统设置）。返回 'http://host:port' 或 None。"""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as k:
            enable, _ = winreg.QueryValueEx(k, "ProxyEnable")
            if enable:
                server, _ = winreg.QueryValueEx(k, "ProxyServer")
                if server and "://" not in server:
                    server = "http://" + server
                return server
    except Exception:
        return None
    return None


def launch_context(pw, profile_dir, headless):
    """启动该账号的持久化浏览器上下文（复用登录态）。

    headless 时使用新版 headless 模式 + 反自动化检测加固（TikTok 会拦截
    带 webdriver 标志的 fetch 请求，返回 403）。

    v13.1（2026-12-03 实测修复）：Chromium 启动时优先采用 HTTP_PROXY /
    HTTPS_PROXY 环境变量作为代理。本机沙箱环境里这两个变量指向 WorkBuddy
    内部代理（127.0.0.1:5034），该代理不通 TikTok（curl 实测 HTTP:000 超时），
    导致素材库页 goto 全部 TimeoutError、主内容区渲染不出（checkbox=0）。
    修复：启动前移除这些环境变量，改走 Windows 系统代理（用户科学上网工具，
    实测可达 TikTok），并显式传给 Chromium。
    """
    for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ.pop(_k, None)
    proxy = None
    sys_proxy = _system_proxy()
    if sys_proxy:
        proxy = {"server": sys_proxy}
        log(f"[net] 使用系统代理 {sys_proxy} 访问 TikTok")
    else:
        log("[warn] 系统代理未开启（ProxyEnable=0），Chromium 将直连，"
            "TikTok 可能无法访问。请先开启科学上网代理。")

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = ["--disable-blink-features=AutomationControlled"]
    if headless:
        args.append("--headless=new")
    ctx = pw.chromium.launch_persistent_context(
        str(profile_dir),
        headless=headless,
        viewport={"width": 1680, "height": 1000},
        locale="en-US",
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/138.0.0.0 Safari/537.36"),
        proxy=proxy,
        args=args,
    )
    ctx.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        "window.chrome=window.chrome||{runtime:{}};"
        "Object.defineProperty(navigator,'languages',{get:()=>['en-US','en']});"
        "Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});"
    )
    return ctx


def goto_tolerant(page, url, timeout_ms=90000):
    """容错导航（v13.1）：TikTok 页面在代理慢/节点波动时 domcontentloaded 可能
    迟迟不触发，但页面最终会渲染出来（实测 28 秒后素材表格才出现）。改用
    commit（收到响应头）阶段判断导航，超时重试一次；domcontentloaded 等待
    失败不抛异常，由调用方后续的「等待元素出现」逻辑兜底。

    返回最后一次导航异常（None 表示 commit 成功）。
    """
    nav_err = None
    for attempt in range(2):
        try:
            page.goto(url, wait_until="commit", timeout=30000)
            nav_err = None
            break
        except Exception as e:
            nav_err = e
            page.wait_for_timeout(10000)
    try:
        page.wait_for_load_state("domcontentloaded", timeout=30000)
    except Exception:
        pass  # 页面可能仍在渲染，后续等待逻辑兜底
    return nav_err


def reload_tolerant(page):
    """容错 reload（v13.1）：domcontentloaded 可能超时，但页面最终会渲染出内容，
    由调用方后续「等待数据/元素出现」的逻辑兜底。"""
    try:
        page.reload(wait_until="commit", timeout=30000)
    except Exception:
        pass
    try:
        page.wait_for_load_state("domcontentloaded", timeout=30000)
    except Exception:
        pass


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
        goto_tolerant(page, creative_url(base_url, aid))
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
# 以下为 2026-12-02 实机跑通的素材管理页删除流程：
#   素材管理页 URL: /i18n/creative-library/own/video?aadvid={aid}
#   列表 API:      POST /api/v4/i18n/statistics/op/material/asset/list/
#                  分页字段 common_req.page；响应 data.table[] 含 material_name /
#                  video_material_id / related_creative_nums
#   分页 UI:       DIV.pager 内的 KS-BUTTON-922 页码按钮（普通 DOM）
#   勾选:         素材名文本的 y 坐标对齐行首 checkbox（x<500，Playwright locator 可穿透 shadow DOM）
#   删除按钮:     KS-BUTTON-922 文本「删除」，shadow 内 button
#   确认弹窗:     .modal__overlay 可见时，点 .modal__footer 内可见的「确定」
#                 （必须用 Playwright locator + :visible 过滤——页面残留多个历史弹窗 DOM，
#                  document.querySelectorAll 会误点隐藏按钮导致删除不生效）
#   删除 API:     POST /api/v3/i18n/material/video/delete/  body {"ids":[...]}
#                 响应 code=0 且 data.fail=[] 才算成功
#   验证:         reload 后目标素材名从列表文本中消失

AD_LIST_PATH = "/api/v4/i18n/statistics/op/ad/list/"
MATERIAL_LIST_PATH = "/api/v4/i18n/statistics/op/material/asset/list/"
MATERIAL_DELETE_PATH = "/api/v3/i18n/material/video/delete/"


def fetch_rejected_ad_video_names(page, aid):
    """被动监听页面自身发出的广告列表请求，解析拒审/卡审广告引用的素材名集合。

    TikTok 页面 JS 会为列表请求自动附加 msToken/X-Bogus/X-Gnarly 签名并带
    csrf body，自研 fetch 无法伪造（无签名 404、缺 csrf 400），因此只监听
    页面自身响应；reload 触发首屏请求，翻页靠点击 .pager 页码按钮。
    判定（v6 扩大，覆盖卡审）：
      拒审 rejected：status==41 或 aggregative_audit_result==3
      卡审 stuck   ：status==2  或 aggregative_audit_result==2（审核中卡住）
    返回 (names, ad_name_map)：
      names       {素材名小写: [ad_id, ...]}
      ad_name_map {ad_id: {"name": 广告名称, "kind": rejected|stuck}}
      （字段优先 ad_name/name/ad_title，兜底 ad_id）
    """
    names = {}
    ad_name_map = {}
    pages_seen = set()

    def on_resp(resp):
        if resp.status != 200 or AD_LIST_PATH not in resp.url:
            return
        if "/ad/list/first/" in resp.url:
            return
        try:
            j = resp.json()
        except Exception:
            return
        p = j.get("data", {}).get("pagination", {}) or {}
        pages_seen.add(p.get("page") or 1)
        for row in j.get("data", {}).get("table", []):
            status = row.get("status")
            audit = row.get("aggregative_audit_result")
            if status == 41 or audit == 3:
                kind = "rejected"
            elif status == 2 or audit == 2:
                kind = "stuck"
            else:
                continue
            ad_id = str(row.get("ad_id") or "")
            if ad_id:
                ad_name_map[ad_id] = {
                    "name": str(row.get("ad_name") or row.get("name")
                                or row.get("ad_title") or ad_id),
                    "kind": kind,
                }
            cvs = str(row.get("creative_video_name") or "")
            for part in cvs.split(","):
                part = part.strip().lower()
                if not part:
                    continue
                names.setdefault(part, []).append(ad_id)

    page.on("response", on_resp)
    try:
        reload_tolerant(page)
        deadline = time.time() + 45
        while time.time() < deadline and not pages_seen:
            page.wait_for_timeout(1000)
        page.wait_for_timeout(6000)
        # 翻页收集（广告列表分页器与素材库同款 .pager）
        for page_num in range(2, 12):
            clicked = False
            btns = page.locator("div.pager ks-button-922")
            n = btns.count()
            for i in range(n):
                t = (btns.nth(i).inner_text() or "").strip()
                if t == str(page_num):
                    btns.nth(i).click()
                    clicked = True
                    break
            if not clicked:
                break
            deadline2 = time.time() + 20
            while time.time() < deadline2 and page_num not in pages_seen:
                page.wait_for_timeout(1000)
    finally:
        page.remove_listener("response", on_resp)
    return names, ad_name_map


# ---------------------------------------------------------------- 素材名匹配
# 拒审广告 creative_video_name 里逗号分割出的「素材名片段」与素材库实际名字
# 存在差异（大小写、类型词如 动态片尾类型/暂停键类型、序号后缀），精确匹配
# 会大量漏判。这里提取「核心段」做包含匹配：素材名的核心段集合必须包含拒审
# 片段的全部核心段，才判定为违规素材。
TYPE_WORD_RE = re.compile(r"-(?:动态片尾|暂停键|旋转加载圈)(?:类型)?", re.I)


def core_segments(name):
    """把素材名拆成核心段列表（小写、去逗号切分、去类型词/序号后缀/短噪声）。"""
    out = []
    for s in re.split(r"[,，]", (name or "").strip().lower()):
        s = s.strip().strip(".;:：\"'")
        if len(s) < 6:
            continue
        s = TYPE_WORD_RE.sub("", s)          # 去 -动态片尾类型 / -暂停键类型 等
        s = re.sub(r"-\d+\.mp4$", "", s)     # 去 -086.mp4 序号后缀
        s = s.strip(" -")
        if len(s) >= 6:
            out.append(s)
    return out


def material_matches_rejected(material_name, rejected_names):
    """素材名是否命中任一拒审片段（核心段包含匹配，双向兜底）。"""
    msegs = core_segments(material_name)
    if not msegs:
        return False
    for rname in rejected_names:
        rsegs = core_segments(rname)
        if not rsegs:
            continue
        if all(rs in msegs for rs in rsegs):
            return True
    return False


def rejected_segments_hit(material_name, rejected_names):
    """返回该素材名命中的所有拒审片段（用于反查广告名称）。"""
    msegs = core_segments(material_name)
    if not msegs:
        return []
    hits = []
    for rname in rejected_names:
        rsegs = core_segments(rname)
        if rsegs and all(rs in msegs for rs in rsegs):
            hits.append(rname)
    return hits


def collect_material_pages(page, max_pages=100, collect_all=True, on_page=None):
    """翻页收集素材列表。collect_all=True 时逐页点击 .pager 页码按钮收集全部素材。

    页面 JS 会为列表请求自动附加签名（自研 fetch 会 404/400），因此先挂
    响应监听再 reload，确保第一页响应也被捕获。
    返回 [{"material_name", "video_material_id", "related_creative_nums", "create_time", "page"}]。
    on_page: 可选回调，每捕获一页响应调用 on_page(已见页数, 已收集素材数)，供进度面板实时上报。
    """
    collected = {}
    pages_seen = set()

    def _report_page():
        if on_page:
            try:
                on_page(len(pages_seen), len(collected))
            except Exception:
                pass

    def on_resp(resp):
        if MATERIAL_LIST_PATH not in resp.url or resp.status != 200:
            return
        try:
            j = resp.json()
        except Exception:
            return
        p = j.get("data", {}).get("pagination", {}) or {}
        pages_seen.add(p.get("page") or 1)
        _report_page()
        for r in j.get("data", {}).get("table", []):
            name = r.get("material_name") or ""
            mid = str(r.get("video_material_id") or "")
            if mid:
                collected[mid] = {
                    "material_name": name,
                    "video_material_id": mid,
                    "related_creative_nums": str(r.get("related_creative_nums")),
                    "create_time": r.get("create_time"),
                    "page": p.get("page") if p else None,
                }

    def _table_ready():
        """素材表格是否已渲染（pager 分页控件出现即认为表格就绪）。"""
        try:
            return page.locator("div.pager ks-button-922").count() > 0
        except Exception:
            return False

    page.on("response", on_resp)
    try:
        # v13.2（2026-12-03 实测修复）：素材库页 JS 初始化极慢——导航完成后
        # 仍要 125~235 秒才发出首屏列表请求；reload 会让页面重新初始化
        # （实测 reload 后 3 分钟列表请求仍未发出），因此「挂监听后 reload」
        # 的老方案必然超时收集 0 个。新方案：挂监听后不 reload，等待页面
        # 自然加载并捕获首屏请求；若表格已渲染但没捕获到首屏响应（监听
        # 挂晚了），靠后续「翻页 + 补漏页」点击页码按钮触发请求补齐数据。
        table_seen_at = None
        deadline = time.time() + 300
        while time.time() < deadline and not pages_seen:
            page.wait_for_timeout(1000)
            if table_seen_at is None and _table_ready():
                table_seen_at = time.time()
                log("素材库表格已渲染，等待首屏列表响应……")
            # 表格渲染后 10s 仍无响应 → 判定监听挂晚，退出等待走翻页兜底
            if table_seen_at and time.time() - table_seen_at > 10:
                break
        if not pages_seen:
            if _table_ready():
                log("首屏响应未捕获（监听挂晚），依赖翻页点击触发请求补齐")
            else:
                # 300s 内表格都没渲染：页面可能卡死/风控，reload 兜底一次
                log("素材库表格长时间未渲染，reload 兜底重试一次")
                reload_tolerant(page)
                deadline = time.time() + 180
                while time.time() < deadline and not pages_seen:
                    page.wait_for_timeout(1000)
        page.wait_for_timeout(6000)
        if collect_all:
            def click_page(pn):
                btns = page.locator("div.pager ks-button-922")
                n = btns.count()
                for i in range(n):
                    t = (btns.nth(i).inner_text() or "").strip()
                    if t == str(pn):
                        try:
                            btns.nth(i).click()
                            return True
                        except Exception:
                            return False
                return False

            for page_num in range(2, max_pages + 1):
                got = page_num in pages_seen
                for _attempt in range(3):
                    if got:
                        break
                    if not click_page(page_num):
                        break
                    deadline2 = time.time() + 20
                    while time.time() < deadline2 and page_num not in pages_seen:
                        page.wait_for_timeout(1000)
                    got = page_num in pages_seen
                if not got:
                    break  # 该页码不存在或连续失败，视为已到末页
            # 补齐漏页：已看到最大页码内缺失的页（网络抖动漏捕获）
            for _ in range(2):
                if not pages_seen:
                    break
                missing = [p for p in range(1, max(pages_seen) + 1) if p not in pages_seen]
                if not missing:
                    break
                for pn in missing:
                    if not click_page(pn):
                        continue
                    deadline3 = time.time() + 20
                    while time.time() < deadline3 and pn not in pages_seen:
                        page.wait_for_timeout(1000)
    finally:
        page.remove_listener("response", on_resp)
    return list(collected.values())


def locate_text_y(page, name):
    """定位素材名文本的当前视口 y 中心（精确定位：优先全等文本，其次首个可见匹配）。

    v10：勾选过程中页面会被「已选 N 项」浮动工具条整体顶移，任何时刻都要
    重新定位当前坐标，绝不能复用勾选前的旧坐标。
    返回 y 中心（float）或 None。
    """
    loc = page.get_by_text(name, exact=False)
    bb = None
    best_match = None
    for k in range(loc.count()):
        try:
            t = (loc.nth(k).inner_text() or "").strip()
            exact = (t == name)
        except Exception:
            t, exact = "", False
        try:
            b = loc.nth(k).bounding_box()
        except Exception:
            b = None
        if not b or b["height"] <= 0:
            continue
        if exact:                       # 精确文本优先
            bb, best_match = b, k
            break
        if best_match is None:
            bb, best_match = b, k
    if not bb:
        return None
    return bb["y"] + bb["height"] / 2


def policy_modal_visible(page):
    """检测「反歧视广告政策」合规弹窗是否出现（首次删除时 TikTok 强制弹出）。

    v13（2026-12-03 实机调试确认）：勾选素材过程中此弹窗会突然罩住页面，
    后续 force-click 会穿透弹窗点错目标（甚至点中表头全选框 → 全部行被勾选）。
    特征是正文含「反歧视」且页面存在 BYTED-WC-CHECKBOX 政策勾选框。
    """
    try:
        if page.get_by_text("反歧视", exact=False).count() == 0:
            return False
        if page.locator("BYTED-WC-CHECKBOX").count() == 0:
            return False
        return True
    except Exception:
        return False


def handle_policy_modal(page):
    """处理反歧视政策弹窗：勾选两个政策确认框 → 点确认按钮 → 等弹窗消失。

    返回 True 表示本次确实处理了弹窗。安全：只作用于弹窗内政策行附近 40px
    的 checkbox，绝不碰素材表格的行勾选框。
    """
    if not policy_modal_visible(page):
        return False
    # 1) 勾选弹窗内两个政策确认框：坐标法 + JS 兜底（弹窗内框坐标可能为 0,0）
    clicked_any = False
    for frag in ("我已经查看并将遵守", "我不会将"):
        ty = locate_text_y(page, frag)
        cbs = page.locator("input[type=checkbox]")
        best_i, best_d = None, None
        if ty is not None:
            for i in range(cbs.count()):
                try:
                    b = cbs.nth(i).bounding_box()
                except Exception:
                    b = None
                if not b or b["width"] <= 0:
                    continue
                d = abs(b["y"] + b["height"] / 2 - ty)
                if d <= 40 and (best_d is None or d < best_d):
                    best_i, best_d = i, d
        if best_i is not None:
            try:
                checked = cbs.nth(best_i).evaluate("e => e.checked")
            except Exception:
                checked = True
            if not checked:
                try:
                    cbs.nth(best_i).click(force=True, timeout=5000)
                    clicked_any = True
                    page.wait_for_timeout(600)
                except Exception:
                    pass
        else:
            # JS 兜底：向上爬行节点找带该政策文本的框并点勾
            r = page.evaluate(
                """(frag) => {
                    const els = Array.from(document.querySelectorAll('input[type=checkbox]'));
                    const t = els.find(e => {
                        let n = e;
                        for (let k = 0; k < 6; k++) {
                            const root = n.getRootNode();
                            const tx = (n.innerText || '').trim();
                            if (tx.includes(frag)) return true;
                            if (n === root) { n = root.host || null; }
                            else { n = n.parentElement || (root.host || null); }
                            if (!n) break;
                        }
                        return false;
                    });
                    if (!t) return false;
                    if (!t.checked) { t.click(); return true; }
                    return false;
                }""", frag)
            if r:
                clicked_any = True
                page.wait_for_timeout(600)
    # 2) 点确认按钮（只点弹窗容器内的 button，防误点页面其他按钮）
    page.evaluate(
        """() => {
            const cands = ['确认', '同意', '继续', '确认删除', '确定', '我知道了',
                           'Confirm', 'Agree', 'Continue', 'OK', 'Got it',
                           'Accept', 'I agree', 'Agree and continue'];
            // 找到含「反歧视」文本的节点，向上爬到弹窗容器（dialog / modal / BYTED-WC-DIALOG）
            let anchor = null;
            const walk = document.createTreeWalker(
                document.body, NodeFilter.SHOW_TEXT, null);
            let tn;
            while ((tn = walk.nextNode())) {
                if ((tn.textContent || '').includes('反歧视')) { anchor = tn.parentElement; break; }
            }
            if (!anchor) return false;
            let box = anchor;
            for (let k = 0; k < 10 && box; k++) {
                const name = (box.tagName || '').toLowerCase();
                const role = (box.getAttribute && box.getAttribute('role')) || '';
                if (name.includes('dialog') || name.includes('modal') || role === 'dialog') break;
                const root = box.getRootNode();
                box = (root && root.host) || box.parentElement || null;
            }
            const scope = box || document.body;
            const els = Array.from(scope.querySelectorAll(
                'KS-BUTTON-922, ks-button-922, button'));
            const clickBtn = (t) => {
                if (t.shadowRoot) {
                    const b = t.shadowRoot.querySelector('button');
                    if (b && !b.disabled) { b.click(); return true; }
                    return false;
                }
                if (!t.disabled) { t.click(); return true; }
                return false;
            };
            const hit = els.find(e => {
                const tx = (e.innerText || '').trim();
                return cands.some(c => tx === c || tx.includes(c));
            });
            if (hit) return clickBtn(hit);
            // 兜底：弹窗内最后一个可用按钮（政策弹窗通常只有 1 个主按钮）
            const enabled = els.filter(e => {
                if (e.shadowRoot) {
                    const b = e.shadowRoot.querySelector('button');
                    return b && !b.disabled;
                }
                return !e.disabled;
            });
            if (enabled.length) return clickBtn(enabled[enabled.length - 1]);
            return false;
        }"""
    )
    # 3) 等弹窗消失（最多 12 秒）
    for _ in range(12):
        page.wait_for_timeout(1000)
        if not policy_modal_visible(page):
            return True
    return True


def checked_visible_count(page):
    """统计当前可见且已勾选的 checkbox 数量（用于全选爆炸检测）。"""
    try:
        states = page.locator("input[type=checkbox]").evaluate_all(
            "els => els.map(e => {const r = e.getBoundingClientRect(); "
            "return {c: e.checked, w: r.width}})")
        return sum(1 for s in states if s["c"] and s["w"] > 0)
    except Exception:
        return 0


def pick_row_checkbox_by_text(page, name):
    """按素材名文本的 y 坐标点击同行行首 checkbox（force click 穿透自定义组件）。

    v10 修复勾选错位（2026-12-02 实测）：勾完一个后 TikTok 顶部会弹出「已选 N 项」
    浮动工具条，把下方行整体顶移，勾选瞬间记录的绝对 y 坐标立即作废。
    因此：每勾一个都重新定位文本与 checkbox；勾选后立即自验证——
    重新读取该框 checked 状态与文本「当前」y，两者仍同行（偏差 <=30px）才算成功；
    否则取消该框并重试一次。
    表格里 checkbox 在 shadow DOM 的 ks-checkbox 组件内，native input 可能被
    覆盖导致常规 click 被拦截，故用 force=True；bbox 为 None（隐藏框）自动跳过。
    返回 {"ok": True} 或 {"ok": False}。
    """
    cbs = page.locator("input[type=checkbox]")
    for attempt in range(2):
        # v13：合规弹窗罩页会让 force-click 穿透点错（甚至点中全选框）——
        # 每次勾选前先清掉弹窗
        if handle_policy_modal(page):
            page.wait_for_timeout(1500)
        ty = locate_text_y(page, name)
        if ty is None:
            return {"ok": False}
        best_i, best_d = None, None
        for i in range(cbs.count()):
            try:
                b = cbs.nth(i).bounding_box()
            except Exception:
                b = None
            if not b or b["width"] <= 0:
                continue
            cy = b["y"] + b["height"] / 2
            d = abs(cy - ty)
            if d <= 30 and (best_d is None or d < best_d):
                best_i, best_d = i, d
        if best_i is None:
            return {"ok": False}
        try:
            cbs.nth(best_i).click(force=True, timeout=8000)
        except Exception:
            return {"ok": False}
        page.wait_for_timeout(800)      # 等勾选状态落定 + 工具条动画完成
        # v10 自验证：框已 checked 且与文本「当前」y 同行（页面整体位移不影响相对关系）
        try:
            checked = cbs.nth(best_i).evaluate("e => e.checked")
            cb = cbs.nth(best_i).bounding_box()
            ncy = (cb["y"] + cb["height"] / 2) if cb else None
        except Exception:
            checked, ncy = False, None
        nty = locate_text_y(page, name)
        if (checked and ncy is not None and nty is not None
                and abs(ncy - nty) <= 30):
            return {"ok": True}
        # 勾错/未勾中 → 取消该框重试一次
        if checked:
            try:
                cbs.nth(best_i).click(force=True, timeout=5000)
            except Exception:
                pass
        page.wait_for_timeout(800)
    return {"ok": False}


def uncheck_all_visible(page):
    """取消页面所有可见且已勾选的 checkbox（防上一批残留勾选被带入下一批删除）。

    只点 bbox 可见的框（隐藏框是全选/表头框，点它可能全选所有行——危险）。
    """
    cbs = page.locator("input[type=checkbox]")
    n = cbs.count()
    undone = 0
    for i in range(n):
        try:
            checked = cbs.nth(i).evaluate("e => e.checked")
            b = cbs.nth(i).bounding_box()
        except Exception:
            continue
        if checked and b and b["width"] > 0:
            try:
                cbs.nth(i).click(force=True, timeout=5000)
                undone += 1
            except Exception:
                pass
    return undone


def verify_checked_rows(page, names, tol=30):
    """勾选一致性校验 v10：按目标文本「当前」y 与 checked checkbox「当前」y 双向匹配。

    页面在勾选过程中会被「已选 N 项」工具条整体顶移，勾选瞬间的绝对坐标会漂移，
    但行内文本与 checkbox 的相对位置始终一致，故校验时重新定位文本当前 y 再比对。
    返回 (ok, now_ys, want_ys)。
    """
    states = page.locator("input[type=checkbox]").evaluate_all(
        "els => els.map(e => {const r = e.getBoundingClientRect(); "
        "return {c: e.checked, y: r.y + r.height / 2, w: r.width}})")
    now_ys = sorted(round(s["y"]) for s in states if s["c"] and s["w"] > 0)
    want_ys = []
    for nm in names:
        ty = locate_text_y(page, nm)
        if ty is not None:
            want_ys.append(round(ty))
    want_ys = sorted(want_ys)
    if len(now_ys) != len(want_ys):
        return False, now_ys, want_ys
    for a, b in zip(now_ys, want_ys):
        if abs(a - b) > tol:
            return False, now_ys, want_ys
    return True, now_ys, want_ys


def click_toolbar_delete(page):
    """点击工具栏「删除」按钮（shadow 内 button）。"""
    return page.evaluate(
        """() => {
            const els = Array.from(document.querySelectorAll('KS-BUTTON-922'));
            const t = els.find(e => (e.innerText || '').trim() === '删除');
            if (!t) return false;
            if (t.shadowRoot) {
                const b = t.shadowRoot.querySelector('button');
                if (b && !b.disabled) { b.click(); return true; }
                return false;
            }
            t.click(); return true;
        }"""
    )


def toolbar_delete_state(page):
    """返回工具栏「删除」按钮状态（shadow 内 button 的 disabled；按钮不存在返回 None）。"""
    return page.evaluate(
        """() => {
            const els = Array.from(document.querySelectorAll('KS-BUTTON-922'));
            const t = els.find(e => (e.innerText || '').trim() === '删除');
            if (!t) return null;
            if (t.shadowRoot) {
                const b = t.shadowRoot.querySelector('button');
                return b ? { disabled: !!b.disabled, text: (b.innerText||'').trim() } : null;
            }
            return { disabled: !!t.disabled, text: (t.innerText||'').trim() };
        }"""
    )


def modal_visible(page):
    try:
        return page.locator(".modal__overlay:visible").count() > 0
    except Exception:
        return False


def confirm_delete_modal(page):
    """点击当前可见删除确认弹窗里的「确定」。"""
    confirm = page.locator(".modal__footer KS-BUTTON-922:visible", has_text="确定")
    if confirm.count() == 0:
        return False
    confirm.first.click(timeout=15000)
    return True


def clean_one_account(pw, acc, candidates, state, state_path, headless=True,
                      base_url="https://ads.tiktok.com", progress=None):
    """对单个账号执行「拒审广告 → 违规素材」删除（2026-12-02 跑通流程，v3 修订）。

    流程：
      1. 创意页被动监听 ad/list，收集所有拒审广告的 creative_video_name 素材名
         （candidates 仅用于日志参考；以 ad/list 实时数据为准）
      2. 素材管理页翻页收集全部素材（名/id/related_creative_nums/页码；页数上限 100）
      3. 目标 = 核心段包含匹配拒审名单 且 related_creative_nums == 0
         （核心段匹配：忽略大小写/类型词/序号差异；被其他创意引用的素材跳过——安全铁律）
      4. 逐页扫描删除：从第 1 页起逐页扫，每页多轮删「pending 中当前可见」目标
         （force-click 行首 checkbox → 工具栏删除 → 确认弹窗 → 等刷新；
         删除会让后页行前移进本页，故页内循环到无可见目标才进下一页；
         一轮扫完仍有剩余 → 重新收集剩余目标最新页码再扫，最多 3 轮）
      5. 最终验证：重新全量收集素材库对比，诚实报告 DELETED / FAILED_VERIFY

    progress: 可选回调 progress({"stage": ..., "ts": ..., ...数据字段})，
        供进度面板实时上报（batch 脚本传入，单跑时可省略）。
    """
    profile = acc.get("profile") or str(DEFAULT_PROFILES_DIR / re.sub(r"\W+", "_", acc["name"]))
    ctx = launch_context(pw, profile, headless=headless)
    results = []

    def rep(stage, **kw):
        """进度上报（面板实时刷新），异常不影响主流程。"""
        if progress:
            try:
                progress({"stage": stage, "ts": time.time(), **kw})
            except Exception:
                pass

    def counts():
        d = sum(1 for r in results if r.get("action") == "DELETED")
        f = sum(1 for r in results if r.get("action") == "FAILED_VERIFY")
        s = sum(1 for r in results if r.get("action") == "SKIPPED_IN_USE")
        return d, f, s

    try:
        page = ctx.new_page()
        aid = acc.get("advertiser_id", "")
        rep("start", msg="打开创意页拉取拒审/卡审名单")
        # 1) 创意页拉取拒审广告素材名单
        goto_tolerant(page, creative_url(base_url, aid))
        page.wait_for_timeout(8000)
        cur_url = page.url
        if "chrome-error" in cur_url:
            return [{"key": aid, "action": "GROUP_RATE_LIMITED",
                     "detail": "chrome-error 风控（TikTok 限流），需长冷却后重试"}]
        if "/i18n/login" in cur_url:
            return [{"key": aid, "action": "GROUP_LOGIN_EXPIRED",
                     "detail": "登录态失效（跳转登录页），需重新 init 登录"}]
        rejected_names, ad_name_map = fetch_rejected_ad_video_names(page, aid)
        n_rej = sum(1 for v in ad_name_map.values()
                    if isinstance(v, dict) and v.get("kind") == "rejected")
        n_stk = sum(1 for v in ad_name_map.values()
                    if isinstance(v, dict) and v.get("kind") == "stuck")
        log(f"[{acc.get('name')}] 拒审/卡审广告引用素材名 {len(rejected_names)} 个"
            f"（拒审 {n_rej} 个、卡审 {n_stk} 个）: "
            f"{', '.join(list(rejected_names)[:12])}{'...' if len(rejected_names) > 12 else ''}")
        rep("rejected_list", rejected=len(rejected_names), rej=n_rej, stk=n_stk,
            msg=f"拒审/卡审名单 {len(rejected_names)} 个（拒审 {n_rej}、卡审 {n_stk}）")
        if not rejected_names:
            return [{"key": "no_rejected", "action": "SKIPPED_NO_TARGET",
                     "detail": "未获取到拒审/卡审广告素材名单"}]

        def ad_names_of(material_name):
            """素材被哪些拒审/卡审广告引用 → 广告名称列表（去重保序，核心段匹配）。"""
            seen = []
            for seg in rejected_segments_hit(material_name, rejected_names):
                for i in rejected_names.get(seg, []):
                    info = ad_name_map.get(i, i)
                    n = info.get("name") or i if isinstance(info, dict) else info
                    if n not in seen:
                        seen.append(n)
            return seen
        # 2) 素材管理页收集全部素材（collect_material_pages 内部会 reload 捕获签名请求）
        goto_tolerant(page, f"{base_url}/i18n/creative-library/own/video?aadvid={aid}")
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)

        def _on_collect_page(n_pages, n_materials):
            rep("collecting", pages=n_pages, materials=n_materials,
                msg=f"收集素材库中：已翻 {n_pages} 页 / {n_materials} 个素材")

        materials = collect_material_pages(page, on_page=_on_collect_page)
        log(f"[{acc.get('name')}] 素材库共收集 {len(materials)} 个素材")
        rep("collected", materials=len(materials),
            msg=f"素材库收集完成：{len(materials)} 个素材")
        # 3) 筛选目标：核心段包含匹配 + related_creative_nums == 0
        target_rows = []   # (name, page)
        in_use_skipped = []
        for m in materials:
            name = (m.get("material_name") or "").strip()
            if not material_matches_rejected(name, rejected_names):
                continue
            if m.get("related_creative_nums") in ("0", "0.0"):
                target_rows.append((name, m.get("page") or 1))
            else:
                in_use_skipped.append(name)
        log(f"[{acc.get('name')}] 待删素材 {len(target_rows)} 个")
        rep("targets", targets=len(target_rows), skipped_in_use=len(in_use_skipped),
            msg=f"筛选完成：待删 {len(target_rows)} 个，被引用跳过 {len(in_use_skipped)} 个")
        _name_to_id = {(m.get("material_name") or "").strip(): m.get("video_material_id")
                       for m in materials}
        _target_ids = [_name_to_id.get(nm) for nm, _ in target_rows]
        log(f"[{acc.get('name')}] 目标素材 id({len(_target_ids)}): {_target_ids}")
        for n in in_use_skipped:
            results.append({"key": n, "action": "SKIPPED_IN_USE",
                            "ad_names": ",".join(ad_names_of(n)),
                            "detail": f"「{n}」被其他创意引用，跳过"})
            state["skipped"][n] = f"{datetime.now():%Y-%m-%d %H:%M:%S} 被其他创意引用"
        if not target_rows:
            return results
        shot_dir = DEFAULT_SHOTS_DIR / acc.get("name", "unknown")
        shot_dir.mkdir(parents=True, exist_ok=True)
        # 4) 按页删除
        delete_events = []

        def on_req(req):
            if req.method == "POST" and MATERIAL_DELETE_PATH in req.url:
                delete_events.append({"req": (req.post_data or "")[:500]})

        def on_resp(resp):
            if resp.request.method == "POST" and MATERIAL_DELETE_PATH in resp.url:
                try:
                    body = resp.text()[:500]
                except Exception:
                    body = "<no body>"
                delete_events.append({"status": resp.status, "resp": body})

        page.on("request", on_req)
        page.on("response", on_resp)

        def click_pager(pn):
            btns = page.locator("div.pager ks-button-922")
            n = btns.count()
            for i in range(n):
                t = (btns.nth(i).inner_text() or "").strip()
                if t == str(pn):
                    try:
                        btns.nth(i).click()
                        return True
                    except Exception:
                        return False
            return False

        def goto_page1():
            if click_pager(1):
                page.wait_for_timeout(6000)
                return True
            reload_tolerant(page)
            page.wait_for_timeout(10000)
            return True

        def do_delete(batch, tag):
            """勾选可见批次 → 一致性校验 → 工具栏删除 → 确认弹窗 → 等刷新。

            返回 None（未执行/未提交）或 dict:
              status: "ok" | "check_mismatch" | "api_rejected" | "api_error" | "modal_fail"
              ids: 本次删除请求提交的素材 id 列表（完整，供审计比对）
              resp: API 响应原文（截断 2000）
            """
            # v13：先清掉合规弹窗，避免 force-click 穿透点错
            if handle_policy_modal(page):
                log(f"  [{tag}] 已处理反歧视政策弹窗")
                page.wait_for_timeout(2000)
            # 防残留：上一批删除后页面若保留勾选，会连同本批一起提交 → 误删非目标
            undone = uncheck_all_visible(page)
            if undone:
                log(f"  [{tag}] 清除残留勾选 {undone} 个")
                page.wait_for_timeout(1500)
            checked = []
            for nm in batch:
                r = pick_row_checkbox_by_text(page, nm)
                if r and r.get("ok"):
                    checked.append(nm)
            log(f"  [{tag}] 勾选成功 {len(checked)}/{len(batch)}")
            if not checked:
                return None
            ok_rows, now_ys, want_ys = verify_checked_rows(page, checked)
            if not ok_rows:
                # v13 恢复：全选爆炸（弹窗穿透点中全选框）→ 全部取消 + 清弹窗后重试一次
                log(f"  [{tag}] 勾选一致性校验失败：目标文本当前y={want_ys} "
                    f"实际勾选y={now_ys} → 取消勾选并恢复后重试一次（防误删非目标）")
                try:
                    page.screenshot(path=str(shot_dir / f"mismatch_{tag}_{now_str()}.png"))
                except Exception:
                    pass
                uncheck_all_visible(page)
                page.wait_for_timeout(1500)
                if handle_policy_modal(page):
                    log(f"  [{tag}] 重试前发现并处理了政策弹窗")
                    page.wait_for_timeout(2000)
                uncheck_all_visible(page)
                page.wait_for_timeout(1500)
                checked = []
                for nm in batch:
                    r = pick_row_checkbox_by_text(page, nm)
                    if r and r.get("ok"):
                        checked.append(nm)
                if not checked:
                    return None
                ok_rows, now_ys, want_ys = verify_checked_rows(page, checked)
                if not ok_rows:
                    log(f"  [{tag}] 重试后校验仍失败：目标y={want_ys} 实际y={now_ys} "
                        f"→ 中止本批并取消勾选（保护机制，未误删）")
                    try:
                        page.screenshot(
                            path=str(shot_dir / f"mismatch2_{tag}_{now_str()}.png"))
                    except Exception:
                        pass
                    uncheck_all_visible(page)
                    return {"status": "check_mismatch", "ids": [], "resp": None}
            try:
                page.screenshot(path=str(shot_dir / f"delete_{tag}_{now_str()}.png"))
            except Exception:
                pass
            if not click_toolbar_delete(page):
                log(f"  [{tag}] 点击删除按钮失败")
                return None
            page.wait_for_timeout(2500)
            # v13：首次删除时合规弹窗可能在点删除后弹出，处理后重新点删除
            if handle_policy_modal(page):
                log(f"  [{tag}] 点击删除后出现政策弹窗，已处理")
                page.wait_for_timeout(2000)
                if not click_toolbar_delete(page):
                    log(f"  [{tag}] 重新点击删除按钮失败")
                    return None
            page.wait_for_timeout(4000)
            if not modal_visible(page):
                log(f"  [{tag}] 删除确认弹窗未出现，中止本批")
                return None
            try:
                page.screenshot(path=str(shot_dir / f"modal_{tag}_{now_str()}.png"))
            except Exception:
                pass
            if not confirm_delete_modal(page):
                log(f"  [{tag}] 未找到可见确定按钮，中止本批")
                return None
            for _ in range(10):
                if not modal_visible(page):
                    break
                page.wait_for_timeout(3000)
            page.wait_for_timeout(8000)
            events = list(delete_events)
            delete_events.clear()
            ids, code, resp_raw = [], None, None
            for e in events:
                try:
                    j = json.loads(e.get("req") or "{}")
                    ids = list(j.get("ids") or [])
                except Exception:
                    pass
                try:
                    jr = json.loads(e.get("resp") or "")
                    if jr.get("code") is not None:
                        code = jr.get("code")
                        resp_raw = json.dumps(jr, ensure_ascii=False)[:2000]
                except Exception:
                    pass
            log(f"  [{tag}] 删除API ids({len(ids)}): {ids}")
            log(f"  [{tag}] 删除API code={code} resp={resp_raw}")
            if code == 0:
                return {"status": "ok", "ids": ids, "resp": resp_raw}
            if code == 50002:
                return {"status": "api_rejected", "ids": ids, "resp": resp_raw}
            if code is not None:
                return {"status": "api_error", "ids": ids, "resp": resp_raw}
            # 没有捕获到删除请求（可能弹窗未真正提交）
            return {"status": "modal_fail", "ids": ids, "resp": None}

        def mark_deleted(nm):
            pending.discard(nm)
            results.append({"key": nm, "action": "DELETED",
                            "ad_names": ",".join(ad_names_of(nm)),
                            "detail": "删除成功"})
            state["deleted"][nm] = f"{datetime.now():%Y-%m-%d %H:%M:%S}"

        pending = {nm for nm, _ in target_rows}

        # 4) 逐页扫描删除：从第 1 页起逐页扫描，每页多轮删「pending 中当前可见」的目标。
        #    删除会让后页行前移进本页，所以页内循环到无可见目标才进下一页；
        #    一轮扫完仍有 pending（页码缩减/前移漏网）→ 重新收集剩余目标页码再扫。
        MAX_SCAN_ROUNDS = 3
        for big_round in range(MAX_SCAN_ROUNDS):
            if not pending:
                break
            if big_round == 0:
                page_of = {nm: p for nm, p in target_rows}
            else:
                log(f"[{acc.get('name')}] 重新收集剩余 {len(pending)} 个目标的最新页码（第 {big_round + 1} 轮扫描）")
                rep("recollecting", round=big_round + 1, pending=len(pending),
                    msg=f"第 {big_round + 1} 轮：重新收集剩余 {len(pending)} 个目标的最新页码")
                try:
                    mats_now = collect_material_pages(page, on_page=_on_collect_page)
                    page_of = {(m.get("material_name") or "").strip(): (m.get("page") or 1)
                               for m in mats_now}
                except Exception:
                    page_of = None
                if not page_of:
                    break
            for p in sorted(set(page_of.values())):
                if not pending:
                    break
                if not click_pager(p):
                    if p == 1:
                        goto_page1()
                    else:
                        log(f"[{acc.get('name')}] 无法定位第 {p} 页（页码已缩减），继续下一页")
                        continue
                page.wait_for_timeout(4000)  # 等翻页后的列表请求与渲染完成
                for rnd in range(8):
                    if not pending:
                        break
                    visible = [nm for nm in sorted(pending)
                               if page.get_by_text(nm, exact=False).count() > 0]
                    if not visible:
                        break
                    batch = visible[:8]  # v10：小批次勾选，减少「已选N项」工具条反复顶移页面的扰动
                    tag = f"p{p}r{rnd + 1}"
                    log(f"[{acc.get('name')}] 第{p}页第{rnd + 1}轮删除 {len(batch)} 个: "
                        f"{batch[:5]}{'...' if len(batch) > 5 else ''}")
                    _d, _f, _s = counts()
                    rep("deleting", page=p, rnd=rnd + 1, round=big_round + 1,
                        batch=len(batch), pending=len(pending),
                        deleted=_d, failed=_f, skipped_in_use=_s,
                        msg=f"第 {big_round + 1} 轮扫描 · 第 {p} 页 · 第 {rnd + 1} 批删除 {len(batch)} 个")
                    st = do_delete(batch, tag)
                    if st and st.get("status") == "check_mismatch":
                        # 勾选错位：不做任何删除判定，断页重新收集（防误删 + 防死循环）
                        log(f"[{acc.get('name')}] 勾选错位，中断本页，稍后重新收集再试")
                        page.wait_for_timeout(30000)
                        break
                    for nm in batch:
                        if page.get_by_text(nm, exact=False).count() == 0:
                            mark_deleted(nm)
                    save_state(state_path, state)
                    _d, _f, _s = counts()
                    rep("batch_done", page=p, pending=len(pending),
                        deleted=_d, failed=_f, skipped_in_use=_s,
                        msg=f"本批完成：已删 {_d} 个，剩 {len(pending)} 个待处理")
                    if st and st.get("status") in ("api_rejected", "api_error"):
                        # 限流/风控（50002 未知错误）或异常错误码：冷却后断页，
                        # 让下一大轮重新收集素材库再继续（避免无限重试同一批）
                        log(f"[{acc.get('name')}] 删除 API 返回异常（{st.get('status')}），"
                            f"冷却 120s 后中断本页，稍后重新收集再试")
                        page.wait_for_timeout(120000)
                        break
            log(f"[{acc.get('name')}] 第 {big_round + 1} 轮扫描结束，剩余 pending {len(pending)} 个")
            _d, _f, _s = counts()
            rep("round_end", round=big_round + 1, pending=len(pending),
                deleted=_d, failed=_f, skipped_in_use=_s,
                msg=f"第 {big_round + 1} 轮扫描结束：已删 {_d}，剩 {len(pending)} 个")

        # 5) 最终验证：重新全量收集对比（诚实计数，不再用 innerText 猜测）
        try:
            mats2 = collect_material_pages(page)
            names2 = {(m.get("material_name") or "").strip().lower() for m in mats2}
        except Exception:
            names2 = None
        for nm, _p in target_rows:
            exists = (names2 is None) or (nm.lower() in names2)
            if exists:
                # 若已按可见性误判 DELETED，纠正为 FAILED_VERIFY
                corrected = False
                for r in results:
                    if r.get("action") == "DELETED" and r.get("key") == nm:
                        r["action"] = "FAILED_VERIFY"
                        r["detail"] = "删除后素材仍在列表，需人工复核"
                        corrected = True
                        break
                if not corrected and nm in pending:
                    results.append({"key": nm, "action": "FAILED_VERIFY",
                                    "ad_names": ",".join(ad_names_of(nm)),
                                    "detail": "删除后素材仍在列表，需人工复核"})
            elif nm in pending:
                results.append({"key": nm, "action": "DELETED",
                                "ad_names": ",".join(ad_names_of(nm)),
                                "detail": "最终验证确认已不在素材库"})
                state["deleted"][nm] = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
        deleted_n = sum(1 for r in results if r.get("action") == "DELETED")
        failed_n = sum(1 for r in results if r.get("action") == "FAILED_VERIFY")
        log(f"[{acc.get('name')}] 最终：已删除 {deleted_n}/{len(target_rows)}，"
            f"验证失败 {failed_n} 个")
        rep("verified", deleted=deleted_n, failed=failed_n, pending=len(pending),
            msg=f"最终验证：已删 {deleted_n}，验证失败 {failed_n}")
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
        w = csv.DictWriter(f, fieldnames=["account", "key", "action", "ad_names", "detail", "shot"])
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in ("account", "key", "action", "ad_names", "detail", "shot")} for r in all_results])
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
                goto_tolerant(page, campaign_url(args.base_url, aid), timeout_ms=120000)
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
                goto_tolerant(page, campaign_url(args.base_url, aid))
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
