# -*- coding: utf-8 -*-
"""probe7: 单独重查 G3 广告列表（probe6 未捕获到响应）。"""
import json
import sys
import time
from collections import Counter

sys.path.insert(0, ".")
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

AID = "7711274893148438548"
NAME = "账号1-广告组3"


def main():
    acc = {"name": NAME, "advertiser_id": AID,
           "profile": "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1"}
    with sync_playwright() as pw:
        ctx = core.launch_context(pw, acc["profile"], headless=True)
        page = ctx.new_page()
        base = "https://ads.tiktok.com"
        page.goto(core.creative_url(base, AID), wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(10000)
        cur = page.url
        print("url_after:", cur, flush=True)
        if "chrome-error" in cur:
            print(json.dumps({"error": "chrome-error"}, ensure_ascii=False)); return
        if "/i18n/login" in cur:
            print(json.dumps({"error": "login"}, ensure_ascii=False)); return

        caps = {"responses": [], "rows": []}
        def on_resp(resp):
            if resp.status != 200 or core.AD_LIST_PATH not in resp.url:
                return
            if "/ad/list/first/" in resp.url:
                return
            try:
                j = resp.json()
            except Exception as e:
                caps["responses"].append({"err": str(e)})
                return
            p = j.get("data", {}).get("pagination", {}) or {}
            caps["responses"].append({
                "url": resp.url[-80:],
                "page": p.get("page"),
                "total": p.get("total"),
                "table_len": len(j.get("data", {}).get("table", [])),
            })
            for row in j.get("data", {}).get("table", []):
                caps["rows"].append(row)
        page.on("response", on_resp)
        try:
            page.reload(wait_until="domcontentloaded", timeout=90000)
            deadline = time.time() + 50
            while time.time() < deadline and not caps["responses"]:
                page.wait_for_timeout(1000)
            page.wait_for_timeout(8000)
            for pn in range(2, 12):
                clicked = False
                btns = page.locator("div.pager ks-button-922")
                for i in range(btns.count()):
                    if (btns.nth(i).inner_text() or "").strip() == str(pn):
                        btns.nth(i).click()
                        clicked = True
                        break
                if not clicked:
                    break
                d2 = time.time() + 20
                while time.time() < d2 and not any(
                        r.get("page") == pn for r in caps["responses"]):
                    page.wait_for_timeout(1000)
        finally:
            page.remove_listener("response", on_resp)

        rows = caps["rows"]
        stat = Counter(str(r.get("status")) for r in rows)
        audit = Counter(str(r.get("aggregative_audit_result")) for r in rows)
        rejected = [r for r in rows
                    if r.get("status") == 41 or r.get("aggregative_audit_result") == 3]
        out = {
            "responses": caps["responses"],
            "rows_collected": len(rows),
            "status_dist": dict(stat),
            "audit_dist": dict(audit),
            "rejected_count": len(rejected),
            "rejected": [{
                "ad_id": str(r.get("ad_id") or ""),
                "ad_name": str(r.get("ad_name") or r.get("name") or ""),
                "creative_video_name": str(r.get("creative_video_name") or "")[:120],
            } for r in rejected[:10]],
            # 页面当前可见行数（DOM 顺序法统计粗粒度可见文本行）
            "body_has_no_data": "没有数据" in (page.inner_text("body") or "")
                                 or "暂无数据" in (page.inner_text("body") or ""),
        }
        print(json.dumps(out, ensure_ascii=False), flush=True)
        with open("probe7_g3_ads.json", "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        ctx.close()


if __name__ == "__main__":
    main()
