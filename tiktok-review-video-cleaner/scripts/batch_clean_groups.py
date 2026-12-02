# -*- coding: utf-8 -*-
"""批量清理账号1 下 8 个广告组的违规视频素材（headless 后台运行，不弹浏览器窗口）。

- 复用核心脚本 clean_one_account 的跑通流程（拒审名单 → 素材库收集 → related=0 删除 → API 验证）
- v9 登录态副本隔离（2026-12-02 实测修复）：v8 首测发现多线程并行时
  共享同一个 profile 目录 → 多个 Chromium 实例抢同一 Cookies 文件/SingletonLock，
  导致 6 个账号中 3 个登录失效、1 个页面被 detach。v9 改为：
  启动前为每个账号从主 profile 复制一份「登录态副本」（只复制登录关键文件，
  跳过 400M 缓存），每个线程用各自副本启动 → 文件零共享、无锁冲突；
  主 profile 原件不被任何并行线程使用，永不被污染
- v8 并行（2026-12-02 用户要求）：每个账号 = 一个独立浏览器实例（多开页面），线程池并行跑，
  账号间互不干扰，单个账号登录失效/风控只停它自己，不再拖累其他账号
  （Playwright sync API 官方支持多线程：每线程独立 driver 连接 + 独立 Chromium 实例）
- v7 循环扫删（2026-12-02 用户要求）：每个账号删完一轮后等 ROUND_GAP_S 秒再全量重扫，
  平台冷却期后新冒出的卡审/拒审素材会被下一轮发现并继续删，
  直到某轮扫出「无目标」为止（MAX_ROUNDS 轮安全阀防死循环）
- 错峰启动：各线程间隔 STAGGER_S 秒先后启动，避免多页面同一瞬间并发打 API 触发 TikTok 风控
- 遇 chrome-error 风控自动长冷却重试一次；重试后仍风控停该账号
- v11 实时进度（2026-12-03 用户要求）：核心脚本各阶段上报 progress 回调，
  本脚本聚合写 reports/progress.json；配套 progress_server.py（常驻 HTTP 服务 reports 目录）
  + progress.html（自动刷新面板），浏览器打开 http://127.0.0.1:8765/progress.html
  可实时看到每个账号的阶段/轮数/删除数/待删数/跳过数
- 输出：
    reports/browser_clean_<ts>.json / .csv    （dashboard 页面自动同步展示）
    reports/batch_summary_<ts>.json / .txt    （每组 aadvid + 广告名称 + 删除/跳过统计）
    reports/batch_progress.log               （实时进度）
    reports/progress.json                    （v11：实时进度快照，进度面板轮询）
用法：
    python batch_clean_groups.py --groups "账号1,账号1-广告组4,..."
    python batch_clean_groups.py --all       # 默认：账号1 下全部 8 个广告组
    python batch_clean_groups.py --groups "..." --round-gap 30 --max-rounds 8 --workers 6
    # 进度面板：先起服务 python progress_server.py <reports目录> 8765
    # 再打开 http://127.0.0.1:8765/progress.html
"""
import argparse
import csv
import json
import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

COOLDOWN_S = 90          # （v8 并行后废弃：账号并行跑，不再组间串行冷却）
RATE_LIMIT_COOLDOWN_S = 600  # 触发 chrome-error 风控后的长冷却秒数
ROUND_GAP_S = 30         # v7：删完一轮后二次全量重扫的冷却秒数（平台冷却期）
MAX_ROUNDS = 8           # v7：单账号最多扫删轮数（安全阀，防死循环）
STAGGER_S = 10           # v8：并行错峰启动间隔秒数（防瞬间并发风控）

# v9：复制 profile 副本时跳过的缓存目录（只保留登录态关键文件）
CLONE_SKIP_DIRS = (
    "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache",
    "GrShaderCache", "GraphiteDawnCache", "Media Cache", "BrowserMetrics",
    "Crashpad", "ShaderCache", "component_crx_cache", "extensions_crx_cache",
    "segmentation_platform", "optimization_guide_model_store",
    "OptimizationGuideModelsManifest", "Variations", "Safe Browsing",
    "Last Browser", "Last Version", "shared_proto_db",
)


def clone_login_profile(src_profile, dst_profile):
    """从主 profile 复制一份登录态副本（跳过缓存目录，速度 <3s/份）。

    只复制 Chromium 登录态关键文件：Cookies / Local Storage / IndexedDB /
    Service Worker / Login Data / Network / Session Storage / Preferences /
    Local State。返回 (ok, err)。
    """
    src = Path(src_profile)
    dst = Path(dst_profile)
    try:
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        dst.mkdir(parents=True, exist_ok=True)
        # 顶层：Local State（含加密 key）等小文件
        for p in src.iterdir():
            if p.name == "Default":
                continue
            if p.is_file():
                shutil.copy2(p, dst / p.name)
        # Default 目录：复制除缓存外的所有内容
        src_default = src / "Default"
        dst_default = dst / "Default"
        dst_default.mkdir(parents=True, exist_ok=True)
        if src_default.exists():
            for p in src_default.iterdir():
                if p.name in CLONE_SKIP_DIRS:
                    continue
                if p.is_dir():
                    shutil.copytree(p, dst_default / p.name)
                else:
                    shutil.copy2(p, dst_default / p.name)
        # 校验关键登录文件已复制（新版 Chromium Cookies 在 Default/Network/ 下）
        if not (dst_default / "Cookies").exists() and not (dst_default / "Network" / "Cookies").exists():
            return False, "副本缺少 Cookies 文件"
        return True, ""
    except Exception as e:
        return False, str(e)
GROUPS_DEFAULT = [
    "账号1-广告组1", "账号1-广告组2", "账号1-广告组3", "账号1-广告组4",
    "账号1-广告组5", "账号1-广告组6", "账号1-广告组7", "账号1-广告组8",
]

_LOG_LOCK = threading.Lock()   # v8：多线程写日志/进度文件互斥

# v11：实时进度快照（progress_server.py + progress.html 轮询展示）
PROGRESS = {}          # 账号名 -> 进度 dict（各 worker 线程更新）
_PROG_LOCK = threading.Lock()
PROGRESS_FILE = None   # reports/progress.json 绝对路径（main 里初始化）
_PROGRESS_META = {"started_at": "", "total": 0, "done": False}

# v11：stage -> 面板展示状态文案
STAGE_TEXT = {
    "start": "启动中",
    "rejected_list": "已获取拒审/卡审名单",
    "collecting": "收集素材库中",
    "collected": "素材库收集完成",
    "targets": "筛选目标完成",
    "deleting": "删除中",
    "batch_done": "删除中",
    "recollecting": "重新收集页码",
    "cooling": "冷却等待中",
    "round_end": "本轮扫描结束",
    "verified": "最终验证中",
    "done": "已完成",
    "stopped_rate_limit": "已停止（风控）",
    "stopped_login": "已停止（登录失效）",
    "error": "异常",
}


def now_str():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def plog(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with _LOG_LOCK:
        print(line, flush=True)
        try:
            with open(PROGRESS_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def write_progress_snapshot():
    """把当前各账号进度原子写入 reports/progress.json（进度面板每 2s 轮询）。"""
    if not PROGRESS_FILE:
        return
    with _PROG_LOCK:
        payload = {
            "meta": dict(_PROGRESS_META, updated_at=datetime.now().strftime("%H:%M:%S")),
            "accounts": {k: dict(v) for k, v in PROGRESS.items()},
        }
        tmp = PROGRESS_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, PROGRESS_FILE)
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass


def update_progress(gname, aadvid="", **kw):
    """更新某账号进度并写快照。kw 里 stage 会映射成中文 status_text。"""
    with _PROG_LOCK:
        a = PROGRESS.setdefault(gname, {})
        a.setdefault("aadvid", aadvid)
        stage = kw.get("stage")
        if stage:
            a["status_text"] = STAGE_TEXT.get(stage, stage)
            a["stage"] = stage
        a.update({k: v for k, v in kw.items() if k != "stage"})
        a["updated_at"] = datetime.now().strftime("%H:%M:%S")
    write_progress_snapshot()


def summarize(acc, res):
    """单组统计：按 action 计数 + 涉及的拒审广告名称（去重保序）。"""
    cnt = {}
    ad_names = []
    seen = set()
    for r in res:
        a = r.get("action", "?")
        cnt[a] = cnt.get(a, 0) + 1
        for n in [x for x in str(r.get("ad_names") or "").split(",") if x.strip()]:
            if n not in seen:
                seen.add(n)
                ad_names.append(n)
    return {
        "account": acc.get("name"),
        "advertiser_id": acc.get("advertiser_id"),
        "deleted": cnt.get("DELETED", 0),
        "skipped_in_use": cnt.get("SKIPPED_IN_USE", 0),
        "no_target": cnt.get("SKIPPED_NO_TARGET", 0),
        "rate_limited": cnt.get("GROUP_RATE_LIMITED", 0),
        "login_expired": cnt.get("GROUP_LOGIN_EXPIRED", 0),
        "failed_verify": cnt.get("FAILED_VERIFY", 0),
        "retry": cnt.get("RETRY", 0),
        "group_error": cnt.get("GROUP_ERROR", 0),
        "rejected_ads": ad_names,
    }


def clean_account_worker(acc, round_gap, max_rounds, state, state_path, stagger_s):
    """单个账号的完整循环扫删（v8 并行 worker：独立浏览器实例，线程池并行调用）。

    返回 (acc, acc_results, final_stat)。
    登录失效/风控只停本账号（并行模式下不影响其他账号线程）。
    """
    gname = acc.get("name")
    aid = acc.get("advertiser_id", "")
    acc_results = []     # 该账号所有轮次结果（合并后写报告）
    t_acc0 = time.time()
    rounds_done = 0
    rate_limited_stop = False
    login_expired_stop = False

    # v11：进度回调（核心脚本各阶段实时上报 → 聚合写 progress.json）
    def _on_progress(p):
        q = dict(p)
        q.setdefault("round", rounds_done or 1)
        update_progress(gname, aadvid=aid, **q)

    # 错峰启动：避免多页面同一瞬间并发打 API 触发 TikTok 风控
    if stagger_s > 0:
        update_progress(gname, aadvid=aid, stage="start", msg=f"错峰等待 {stagger_s}s 后启动")
        plog(f"[stagger] 「{gname}」错峰等待 {stagger_s}s 后启动（防并发风控）")
        time.sleep(stagger_s)

    plog(f"[{gname}] 开始（循环扫删：删完等 {round_gap}s 再扫，直到无目标才停，最多 {max_rounds} 轮）")
    try:
        with sync_playwright() as pw:
            for rnd in range(1, max_rounds + 1):
                rounds_done = rnd
                update_progress(gname, aadvid=aid, stage="start",
                                round=rnd, msg=f"第 {rnd} 轮扫描清理")
                plog(f"[{gname}] 第 {rnd}/{max_rounds} 轮扫描清理...")
                t0 = time.time()
                try:
                    res = core.clean_one_account(pw, acc, [], state, state_path,
                                                 headless=True, base_url="https://ads.tiktok.com",
                                                 progress=_on_progress)
                except Exception as e:
                    update_progress(gname, aadvid=aid, stage="error", msg=f"第 {rnd} 轮异常: {e}")
                    plog(f"[error] 「{gname}」第 {rnd} 轮异常: {e}")
                    res = [{"key": "", "action": "GROUP_ERROR", "detail": str(e)}]
                for r in res:
                    r["account"] = gname
                acc_results.extend(res)
                stat = summarize(acc, res)
                plog(f"[{gname}] 第 {rnd} 轮完成: 删除 {stat['deleted']} / "
                     f"被引用跳过 {stat['skipped_in_use']} / 无目标 {stat['no_target']} / "
                     f"验证失败 {stat['failed_verify']} / 风控 {stat['rate_limited']} / "
                     f"登录失效 {stat['login_expired']} / 异常 {stat['group_error']}"
                     f"（耗时 {time.time()-t0:.0f}s）")

                # 风控 → 长冷却重试一次（重试结果计入本轮）
                if stat["rate_limited"]:
                    update_progress(gname, aadvid=aid, stage="cooling",
                                    msg=f"触发风控，长冷却 {RATE_LIMIT_COOLDOWN_S}s 后重试")
                    plog(f"[cool] 「{gname}」触发风控，长冷却 {RATE_LIMIT_COOLDOWN_S}s 后重试一次")
                    time.sleep(RATE_LIMIT_COOLDOWN_S)
                    plog(f"[{gname}] 第 {rnd} 轮风控重试...")
                    try:
                        res2 = core.clean_one_account(pw, acc, [], state, state_path,
                                                      headless=True, base_url="https://ads.tiktok.com",
                                                      progress=_on_progress)
                    except Exception as e:
                        update_progress(gname, aadvid=aid, stage="error", msg=f"重试异常: {e}")
                        plog(f"[error] 「{gname}」重试异常: {e}")
                        res2 = [{"key": "", "action": "GROUP_ERROR", "detail": str(e)}]
                    for r in res2:
                        r["account"] = gname
                    acc_results.extend(res2)
                    stat = summarize(acc, res2)
                    plog(f"[{gname}] 第 {rnd} 轮重试结果: 删除 {stat['deleted']} / "
                         f"风控 {stat['rate_limited']} / 登录失效 {stat['login_expired']} / "
                         f"异常 {stat['group_error']}")
                    if stat["rate_limited"]:
                        # 重试后仍风控：不再空转该账号（其他账号线程不受影响）
                        update_progress(gname, aadvid=aid, stage="stopped_rate_limit",
                                        msg="重试后仍风控，停止该账号")
                        plog(f"[stop] 「{gname}」重试后仍风控，停止该账号的循环扫删")
                        rate_limited_stop = True
                        break

                # 登录失效 → 只停本账号（并行模式下其他账号各自独立登录态，继续跑）
                if stat["login_expired"]:
                    update_progress(gname, aadvid=aid, stage="stopped_login",
                                    msg="登录态失效，停止本账号（需重新 init 登录）")
                    plog(f"[stop] 「{gname}」登录态失效，停止本账号（需重新 init 登录，其他账号不受影响）")
                    login_expired_stop = True
                    break

                # v7 循环判定：
                #   无目标（名单为空） 或 本轮没有删除且没有验证失败 → 账号已干净，停止循环
                if stat["no_target"] > 0 or (stat["deleted"] == 0 and stat["failed_verify"] == 0):
                    update_progress(gname, aadvid=aid, stage="done",
                                    msg=f"已无卡审/拒审目标，循环结束（共 {rnd} 轮）")
                    plog(f"[{gname}] 本轮已无卡审/拒审目标，循环结束（共 {rnd} 轮）")
                    break
                # 本轮删了素材（或删后仍需复核）→ 平台有冷却期，等 round-gap 秒再全量重扫
                if rnd < max_rounds:
                    update_progress(gname, aadvid=aid, stage="cooling",
                                    msg=f"本轮删 {stat['deleted']} 个，等 {round_gap}s 冷却期后再扫")
                    plog(f"[cool] 「{gname}」本轮删除 {stat['deleted']} 个（验证失败 {stat['failed_verify']}），"
                         f"等 {round_gap}s 冷却期后再扫描是否有新目标...")
                    time.sleep(round_gap)
                else:
                    update_progress(gname, aadvid=aid, stage="done",
                                    msg=f"已达最大 {max_rounds} 轮仍有残留，见报告 FAILED_VERIFY")
                    plog(f"[warn] 「{gname}」已达最大 {max_rounds} 轮仍有残留，"
                         f"剩余情况见报告 FAILED_VERIFY，需人工复核")
    except Exception as e:
        update_progress(gname, aadvid=aid, stage="error", msg=f"worker 线程异常: {e}")
        plog(f"[error] 「{gname}」worker 线程异常: {e}")
        acc_results.append({"key": "", "action": "GROUP_ERROR", "detail": str(e)})

    # 正常走完循环但未显式上报结束状态时补一个（如无目标提前返回等分支）
    cur = PROGRESS.get(gname) or {}
    if cur.get("stage") not in ("done", "stopped_rate_limit", "stopped_login", "error"):
        update_progress(gname, aadvid=aid, stage="done", msg=f"结束（共 {rounds_done} 轮）")

    final_stat = summarize(acc, acc_results)
    final_stat["rounds"] = rounds_done
    final_stat["rate_limited_stop"] = rate_limited_stop
    final_stat["login_expired_stop"] = login_expired_stop
    plog(f"[{gname}] 最终（{rounds_done} 轮）: "
         f"删除 {final_stat['deleted']} / 被引用跳过 {final_stat['skipped_in_use']} / "
         f"无目标 {final_stat['no_target']} / 验证失败 {final_stat['failed_verify']} / "
         f"风控 {final_stat['rate_limited']} / 登录失效 {final_stat['login_expired']} / "
         f"异常 {final_stat['group_error']}（总耗时 {time.time()-t_acc0:.0f}s）")
    return acc, acc_results, final_stat


def main():
    global PROGRESS_LOG, PROGRESS_FILE, PROGRESS, _PROGRESS_META
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default=",".join(GROUPS_DEFAULT),
                    help="逗号分隔的广告组名（默认 8 个广告组）")
    ap.add_argument("--accounts", default=None, help="accounts.json 路径")
    ap.add_argument("--state", default=None, help="state 文件路径")
    ap.add_argument("--report-dir", default=None, help="报告目录")
    ap.add_argument("--cooldown", type=int, default=COOLDOWN_S,
                    help="（v8 并行后已废弃，保留参数兼容）")
    ap.add_argument("--round-gap", type=int, default=ROUND_GAP_S,
                    help="v7：每轮删除后二次重扫的冷却秒数（默认 30）")
    ap.add_argument("--max-rounds", type=int, default=MAX_ROUNDS,
                    help="v7：单账号最多扫删轮数（默认 8，防死循环）")
    ap.add_argument("--workers", type=int, default=0,
                    help="v8：并行线程数（每个账号独立浏览器页面），0=与账号数相同（全并行）")
    ap.add_argument("--stagger", type=int, default=STAGGER_S,
                    help="v8：错峰启动间隔秒数（默认 10，防瞬间并发风控，0=完全同时）")
    args = ap.parse_args()

    accounts, _ = core.load_accounts(args.accounts)
    group_names = [g.strip() for g in args.groups.split(",") if g.strip()]
    targets = []
    for name in group_names:
        acc = next((a for a in accounts if a.get("name") == name), None)
        if acc is None:
            plog(f"[warn] 未找到账号「{name}」，跳过")
            continue
        targets.append(acc)
    if not targets:
        plog("[error] 没有可执行的广告组")
        sys.exit(2)

    report_dir = Path(args.report_dir) if args.report_dir else core.DEFAULT_REPORTS_DIR
    report_dir.mkdir(parents=True, exist_ok=True)
    PROGRESS_LOG = str(report_dir / "batch_progress.log")
    PROGRESS_FILE = str(report_dir / "progress.json")
    _PROGRESS_META = {"started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                      "total": len(targets), "done": False}

    state, state_path = core.load_state(args.state)

    workers = args.workers if args.workers > 0 else len(targets)
    workers = min(workers, len(targets))
    plog(f"批量任务启动：{len(targets)} 个广告组 并行 {workers} 线程（每账号独立浏览器页面），headless=True，"
         f"错峰启动间隔 {args.stagger}s，"
         f"循环扫删（每轮删除后等 {args.round_gap}s 重扫，最多 {args.max_rounds} 轮）")
    plog("目标: " + ", ".join(f"{a.get('name')}({a.get('advertiser_id')})" for a in targets))

    # v9：为每个账号复制独立登录态副本（解决共享 profile 并发抢 Cookies 导致登录失效的问题）
    run_dir = Path(core.DEFAULT_PROFILES_DIR) / f"_parallel_{datetime.now():%Y%m%d_%H%M%S}"
    cloned = {}   # name -> 副本路径（任务结束后清理）
    prepared = [] # 副本创建成功的账号
    for i, acc in enumerate(targets):
        src_profile = acc.get("profile") or ""
        if not src_profile or not Path(src_profile).exists():
            plog(f"[warn] 「{acc.get('name')}」profile 目录不存在（{src_profile}），跳过")
            continue
        clone_dir = run_dir / f"{i:02d}_{re.sub(r'[^\w\u4e00-\u9fff-]+', '_', acc.get('name') or str(i))}"
        ok, err = clone_login_profile(src_profile, clone_dir)
        if not ok:
            plog(f"[warn] 「{acc.get('name')}」登录态副本创建失败（{err}），跳过该账号")
            continue
        cloned[acc.get("name")] = clone_dir
        acc2 = dict(acc)          # 浅拷贝：不污染 accounts.json 原件
        acc2["profile"] = str(clone_dir)
        prepared.append(acc2)
        plog(f"[clone] 「{acc2.get('name')}」登录态副本已就绪（隔离并行实例，主 profile 不被占用）")

    if not prepared:
        plog("[error] 没有账号能创建登录态副本")
        sys.exit(2)
    targets = prepared

    # v11：初始化各账号进度（面板即刻可见「等待启动」状态）
    for acc in targets:
        update_progress(acc.get("name"), aadvid=acc.get("advertiser_id", ""),
                        stage="start", msg="等待启动", round=0)
    write_progress_snapshot()

    # v8：线程池并行，每个账号一个独立浏览器实例（多开页面同时扫描+刷新）
    results_by_name = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ttclean") as pool:
        futs = {}
        for i, acc in enumerate(targets):
            f = pool.submit(clean_account_worker, acc, args.round_gap, args.max_rounds,
                            state, state_path, i * args.stagger)
            futs[f] = acc
        for fut in as_completed(futs):
            acc = futs[fut]
            gname = acc.get("name")
            try:
                _, acc_results, final_stat = fut.result()
            except Exception as e:
                plog(f"[error] 「{gname}」并行任务异常退出: {e}")
                acc_results = [{"key": "", "action": "GROUP_ERROR", "detail": str(e)}]
                final_stat = summarize(acc, acc_results)
            results_by_name[gname] = (acc_results, final_stat)
            plog(f"[done] 「{gname}」并行任务结束: 删除 {final_stat['deleted']} / "
                 f"被引用跳过 {final_stat['skipped_in_use']} / 风控 {final_stat['rate_limited']} / "
                 f"登录失效 {final_stat['login_expired']}（{final_stat['rounds']} 轮）")

    # 按用户给定的顺序汇总（并行完成顺序不定）
    all_results = []
    per_group = []
    for acc in targets:
        hit = results_by_name.get(acc.get("name"))
        if not hit:
            continue
        acc_results, final_stat = hit
        per_group.append(final_stat)
        all_results.extend(acc_results)

    ts = now_str()
    # 1) dashboard 同步用的 browser_clean 报告
    base = report_dir / f"browser_clean_{ts}"
    core.save_json(str(base) + ".json", all_results)
    with open(str(base) + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["account", "key", "action", "ad_names", "detail", "shot"])
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in ("account", "key", "action", "ad_names", "detail", "shot")}
                     for r in all_results])
    # 2) 汇总统计
    total_deleted = sum(g["deleted"] for g in per_group)
    summary = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_groups": len(per_group),
        "total_deleted": total_deleted,
        "total_skipped_in_use": sum(g["skipped_in_use"] for g in per_group),
        "groups": per_group,
    }
    sbase = report_dir / f"batch_summary_{ts}"
    core.save_json(str(sbase) + ".json", summary)
    lines = [
        f"TikTok 8 广告组违规素材批量清理汇总（{summary['generated_at']}）",
        f"共 {summary['total_groups']} 个广告组（并行 {workers} 线程），累计删除违规素材 {summary['total_deleted']} 个，"
        f"被其他创意引用跳过 {summary['total_skipped_in_use']} 个",
        "=" * 70,
    ]
    for g in per_group:
        lines.append(f"{g['account']}（aadvid={g['advertiser_id']}，循环扫删 {g.get('rounds', '?')} 轮）")
        lines.append(f"  删除 {g['deleted']} | 被引用跳过 {g['skipped_in_use']} | "
                     f"无目标 {g['no_target']} | 风控 {g['rate_limited']} | "
                     f"登录失效 {g['login_expired']} | 验证失败 {g['failed_verify']} | 异常 {g['group_error']}")
        if g.get("rate_limited_stop"):
            lines.append("  [注意] 重试后仍风控，该账号未清理干净，需人工复核")
        if g.get("login_expired_stop"):
            lines.append("  [注意] 登录态失效，该账号未清理，需重新 init 登录后单独重跑")
        if g["rejected_ads"]:
            lines.append(f"  涉及拒审/卡审广告（{len(g['rejected_ads'])}）: " + "；".join(g["rejected_ads"]))
    with open(str(sbase) + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    plog(f"报告已写入: {base}.json/.csv")
    plog(f"汇总已写入: {sbase}.json/.txt")
    plog(f"全部完成：{len(per_group)} 个广告组，累计删除 {total_deleted} 个违规素材")

    # v11：写最终快照（面板显示「全部完成」）
    _PROGRESS_META["done"] = True
    write_progress_snapshot()

    # v9：清理登录态副本目录（磁盘回收；主 profile 原件从未被并行实例使用）
    try:
        shutil.rmtree(run_dir, ignore_errors=True)
        plog(f"[cleanup] 登录态副本目录已清理: {run_dir}")
    except Exception as e:
        plog(f"[warn] 登录态副本清理失败（可手动删除）: {e}")


if __name__ == "__main__":
    main()
