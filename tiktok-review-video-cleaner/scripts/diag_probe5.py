# -*- coding: utf-8 -*-
"""probe5: G7 素材库当前快照 + 目标匹配统计（50002 中断后审计用）。"""
import json
import sys
sys.path.insert(0, ".")
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

AID = "7711274698587406357"  # 账号1-广告组7


def main():
    acc = {"name": "账号1-广告组7", "advertiser_id": AID,
           "profile": "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1"}
    with sync_playwright() as pw:
        ctx = core.launch_context(pw, acc["profile"], headless=True)
        page = ctx.new_page()
        base = "https://ads.tiktok.com"
        page.goto(f"{base}/i18n/creative-library/own/video?aadvid={AID}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        mats = core.collect_material_pages(page)
        names = [m.get("material_name") or "" for m in mats]
        out = {"count": len(mats),
               "names": sorted(names),
               "ids": sorted(str(m.get("video_material_id") or "") for m in mats)}
        with open("probe5_g7_snapshot.json", "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("count:", len(mats))
        syy = [n for n in names if "SYY" in n.upper() or "syy" in n.lower()]
        print("syy-family in library:", len(syy))
        ctx.close()


if __name__ == "__main__":
    main()
