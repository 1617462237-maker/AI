# -*- coding: utf-8 -*-
"""批量清理账号1 下 8 个广告组的违规视频素材（headless 后台运行，不弹浏览器窗口）。

- 复用核心脚本 clean_one_account 的跑通流程（拒审名单 → 素材库收集 → related=0 删除 → API 验证）
- 每组之间冷却 COOLDOWN_S 秒防 TikTok 限流；遇 chrome-error 风控自动长冷却重试一次
- 登录态失效则停止后续组（避免全部白跑）
- 输出：
    reports/browser_clean_<ts>.json / .csv    （dashboard 页面自动同步展示）
    reports/batch_summary_<ts>.json / .txt    （每组 aadvid + 广告名称 + 删除/跳过统计）
    reports/batch_progress.log               （实时进度）
用法：
    python batch_clean_groups.py --groups "账号1-广告组1,账号1-广告组2,..."
    python batch_clean_groups.py --all       # 默认：账号1 下全部 8 个广告组
"""
import argparse
import csv
import json
import sys
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

COOLDOWN_S = 90          # 每组之间的冷却秒数（限流经验：连续访问会触发风控）
RATE_LIMIT_COOLDOWN_S = 600  # 触发 chrome-error 风控后的长冷却秒数
GROUPS_DEFAULT = [
    "账号1-广告组1", "账号1-广告组2", "账号1-广告组3", "账号1-广告组4",
    "账号1-广告组5", "账号1-广告组6", "账号1-广告组7", "账号1-广告组8",
]


def now_str():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def plog(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with open(PROGRESS_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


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


def main():
    global PROGRESS_LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default=",".join(GROUPS_DEFAULT),
                    help="逗号分隔的广告组名（默认 8 个广告组）")
    ap.add_argument("--accounts", default=None, help="accounts.json 路径")
    ap.add_argument("--state", default=None, help="state 文件路径")
    ap.add_argument("--report-dir", default=None, help="报告目录")
    ap.add_argument("--cooldown", type=int, default=COOLDOWN_S, help="组间冷却秒数")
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

    state, state_path = core.load_state(args.state)
    plog(f"批量任务启动：{len(targets)} 个广告组，headless=True，组间冷却 {args.cooldown}s")
    plog("目标: " + ", ".join(f"{a.get('name')}({a.get('advertiser_id')})" for a in targets))

    all_results = []
    per_group = []
    stop_all = False

    with sync_playwright() as pw:
        for idx, acc in enumerate(targets, 1):
            gname = acc.get("name")
            plog(f"[{idx}/{len(targets)}] 开始处理「{gname}」")
            t0 = time.time()
            try:
                res = core.clean_one_account(pw, acc, [], state, state_path,
                                             headless=True, base_url="https://ads.tiktok.com")
            except Exception as e:
                plog(f"[error] 「{gname}」异常: {e}")
                res = [{"key": "", "action": "GROUP_ERROR", "detail": str(e)}]
            for r in res:
                r["account"] = gname
            all_results.extend(res)
            stat = summarize(acc, res)
            per_group.append(stat)
            plog(f"[{idx}/{len(targets)}] 「{gname}」完成: 删除 {stat['deleted']} / "
                 f"被引用跳过 {stat['skipped_in_use']} / 无目标 {stat['no_target']} / "
                 f"风控 {stat['rate_limited']} / 登录失效 {stat['login_expired']} / "
                 f"异常 {stat['group_error']}（耗时 {time.time()-t0:.0f}s）")

            # 风控 → 长冷却重试一次
            if stat["rate_limited"]:
                plog(f"[cool] 「{gname}」触发风控，长冷却 {RATE_LIMIT_COOLDOWN_S}s 后重试一次")
                time.sleep(RATE_LIMIT_COOLDOWN_S)
                plog(f"[{idx}/{len(targets)}] 「{gname}」重试...")
                try:
                    res2 = core.clean_one_account(pw, acc, [], state, state_path,
                                                  headless=True, base_url="https://ads.tiktok.com")
                except Exception as e:
                    plog(f"[error] 「{gname}」重试异常: {e}")
                    res2 = [{"key": "", "action": "GROUP_ERROR", "detail": str(e)}]
                for r in res2:
                    r["account"] = gname
                all_results.extend(res2)
                stat = summarize(acc, res2)
                per_group[-1] = stat
                plog(f"[{idx}/{len(targets)}] 「{gname}」重试结果: 删除 {stat['deleted']} / "
                     f"风控 {stat['rate_limited']} / 登录失效 {stat['login_expired']} / "
                     f"异常 {stat['group_error']}")

            if stat["login_expired"]:
                plog("[stop] 登录态失效，停止后续广告组（需重新 init 登录）")
                stop_all = True
                break
            # 组间冷却（最后一组不睡）
            if idx < len(targets) and not stop_all:
                plog(f"[cool] 组间冷却 {args.cooldown}s...")
                time.sleep(args.cooldown)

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
        f"共 {summary['total_groups']} 个广告组，累计删除违规素材 {summary['total_deleted']} 个，"
        f"被其他创意引用跳过 {summary['total_skipped_in_use']} 个",
        "=" * 70,
    ]
    for g in per_group:
        lines.append(f"{g['account']}（aadvid={g['advertiser_id']}）")
        lines.append(f"  删除 {g['deleted']} | 被引用跳过 {g['skipped_in_use']} | "
                     f"无目标 {g['no_target']} | 风控 {g['rate_limited']} | "
                     f"登录失效 {g['login_expired']} | 验证失败 {g['failed_verify']} | 异常 {g['group_error']}")
        if g["rejected_ads"]:
            lines.append(f"  涉及拒审广告（{len(g['rejected_ads'])}）: " + "；".join(g["rejected_ads"]))
    with open(str(sbase) + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    plog(f"报告已写入: {base}.json/.csv")
    plog(f"汇总已写入: {sbase}.json/.txt")
    plog(f"全部完成：{len(per_group)} 个广告组，累计删除 {total_deleted} 个违规素材")


if __name__ == "__main__":
    main()
