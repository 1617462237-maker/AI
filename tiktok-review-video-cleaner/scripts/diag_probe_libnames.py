# -*- coding: utf-8 -*-
"""探针：查清广告组7/8 素材库页面渲染内容与素材名匹配关系（诊断用，跑完即删）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

G7 = "7711274698587406357"
G8 = "7711274571034935316"


def probe_group7(pw, acc):
    ctx = core.launch_context(pw, acc.get("profile"), headless=True)
    page = ctx.new_page()
    try:
        aid = acc["advertiser_id"]
        page.goto(core.creative_url("https://ads.tiktok.com", aid),
                  wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(8000)
        names, amap = core.fetch_rejected_ad_video_names(page, aid)
        print(f"[G7] 拒审素材名 {len(names)} 个；广告 {len(amap)} 条")
        print("[G7] 拒审名样例:")
        for i, n in enumerate(list(names)[:8]):
            print(f"    {n}")
        page.goto(f"https://ads.tiktok.com/i18n/creative-library/own/video?aadvid={aid}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        mats = core.collect_material_pages(page, max_pages=20, collect_all=False)
        print(f"[G7] 素材库第一页收集 {len(mats)} 个")
        print("[G7] 素材库 material_name 样例:")
        for m in mats[:8]:
            print(f"    name={m['material_name']!r} mid={m['video_material_id']} rel={m['related_creative_nums']}")
        lowered = set()
        for m in mats:
            lowered.add((m["material_name"] or "").strip().lower())
        exact = sum(1 for n in names if n in lowered)
        contain = 0
        contain_pairs = []
        for n in names:
            for lm in lowered:
                if lm and (n in lm or lm in n):
                    contain += 1
                    if len(contain_pairs) < 8:
                        contain_pairs.append((n, lm))
                    break
        print(f"[G7] 精确匹配 {exact}/{len(names)}，包含匹配 {contain}/{len(names)}")
        for p in contain_pairs:
            print(f"    pair: {p}")
        # 页面 innerText 前 1200 字
        body = page.evaluate("() => document.body.innerText")
        print("[G7] 页面 innerText 前 1200 字:")
        print(body[:1200])
    finally:
        ctx.close()


def probe_group8(pw, acc):
    ctx = core.launch_context(pw, acc.get("profile"), headless=True)
    page = ctx.new_page()
    try:
        aid = acc["advertiser_id"]
        page.goto(f"https://ads.tiktok.com/i18n/creative-library/own/video?aadvid={aid}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        mats = core.collect_material_pages(page, max_pages=20, collect_all=False)
        print(f"[G8] 素材库第一页收集 {len(mats)} 个")
        body = page.evaluate("() => document.body.innerText")
        print("[G8] 页面 innerText 前 2500 字:")
        print(body[:2500])
        if mats:
            m = mats[0]
            nm = m["material_name"]
            mid = m["video_material_id"]
            print(f"[G8] 首素材 name={nm!r} mid={mid}")
            print(f"[G8] innerText 含 name? {nm in body}")
            print(f"[G8] innerText 含 mid? {mid in body}")
            print(f"[G8] innerText 含 mid 后 8 位? {mid[-8:] in body}")
    finally:
        ctx.close()


def main():
    accounts, _ = core.load_accounts()
    by_aid = {a.get("advertiser_id"): a for a in accounts}
    with sync_playwright() as pw:
        if G7 in by_aid:
            print("===== 广告组7 =====")
            probe_group7(pw, by_aid[G7])
            time.sleep(60)
        if G8 in by_aid:
            print("===== 广告组8 =====")
            probe_group8(pw, by_aid[G8])


if __name__ == "__main__":
    main()
