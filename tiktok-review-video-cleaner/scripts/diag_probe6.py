# -*- coding: utf-8 -*-
"""probe6: G1-G6 广告列表状态审计——确认「未获取到拒审素材名单」是真空无还是采集遗漏。

每组输出：ad/list 是否捕获、广告总数、状态分布、拒审广告明细（ad_id/名称/creative_video_name）。
只读观察，不做任何删除。
"""
import json
import sys
import time
from collections import Counter

sys.path.insert(0, ".")
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

GROUPS = [
    ("账号1-广告组1", "7693156540442001428"),
    ("账号1-广告组2", "7711274947108225045"),
    ("账号1-广告组3", "7711274893148438548"),
    ("账号1-广告组4", "7711274846971068436"),
    ("账号1-广告组5", "7711274819148529685"),
    ("账号1-广告组6", "7711274809216303124"),
]


def main():
    out = {}
    with sync_playwright() as pw:
        for name, aid in GROUPS:
            acc = {"name": name, "advertiser_id": aid,
                   "profile": "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1"}
            r = probe_one(pw, acc)
            out[name] = r
            print(json.dumps({name: r}, ensure_ascii=False), flush=True)
            time.sleep(20)  # 组间轻冷却，观察性质
    with open("probe6_g1g6_ads.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved probe6_g1g6_ads.json")


def probe_one(pw, acc):
    name, aid = acc["name"], acc["advertiser_id"]
    ctx = core.launch_context(pw, acc["profile"], headless=True)
    try:
        page = ctx.new_page()
        base = "https://ads.tiktok.com"
        page.goto(core.creative_url(base, aid), wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(8000)
        cur = page.url
        if "chrome-error" in cur:
            return {"error": "chrome-error 风控"}
        if "/i18n/login" in cur:
            return {"error": "登录页（登录态失效）"}
        caps = {"pages": set(), "rows": []}
        def on_resp(resp):
            if resp.status != 200 or core.AD_LIST_PATH not in resp.url:
                return
            if "/ad/list/first/" in resp.url:
                return
            try:
                j = resp.json()
            except Exception:
                return
            p = j.get("data", {}).get("pagination", {}) or {}
            caps["pages"].add(p.get("page") or 1)
            caps["total"] = p.get("total")
            for row in j.get("data", {}).get("table", []):
                caps["rows"].append(row)
        page.on("response", on_resp)
        try:
            page.reload(wait_until="domcontentloaded", timeout=90000)
            deadline = time.time() + 45
            while time.time() < deadline and not caps["pages"]:
                page.wait_for_timeout(1000)
            page.wait_for_timeout(6000)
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
                while time.time() < d2 and pn not in caps["pages"]:
                    page.wait_for_timeout(1000)
        finally:
            page.remove_listener("response", on_resp)

        rows = caps["rows"]
        stat = Counter()
        audit = Counter()
        for r in rows:
            stat[str(r.get("status"))] += 1
            audit[str(r.get("aggregative_audit_result"))] += 1
        rejected = [r for r in rows
                    if r.get("status") == 41 or r.get("aggregative_audit_result") == 3]
        rejected_details = []
        for r in rejected[:30]:
            rejected_details.append({
                "ad_id": str(r.get("ad_id") or ""),
                "ad_name": str(r.get("ad_name") or r.get("name") or r.get("ad_title") or ""),
                "status": r.get("status"),
                "audit": r.get("aggregative_audit_result"),
                "creative_video_name": str(r.get("creative_video_name") or "")[:200],
            })
        return {
            "captured": bool(rows) or bool(caps.get("total") is not None),
            "pages": sorted(caps["pages"]),
            "total": caps.get("total"),
            "rows_collected": len(rows),
            "status_dist": dict(stat),
            "audit_dist": dict(audit),
            "rejected_count": len(rejected),
            "rejected": rejected_details,
            "url_after": cur,
        }
    finally:
        ctx.close()


if __name__ == "__main__":
    main()
