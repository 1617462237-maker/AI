# -*- coding: utf-8 -*-
"""probe8: 9 个账号广告列表非正常状态全量审计（重点抓 status=2「卡审」）。

旧判定 status==41 / audit==3 只覆盖拒审。本探针把 status!=0 或 audit!=1 的
行全部抓出：dump 完整行字段 + 页面显示文本，确认 status=2 的含义及引用素材名。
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
    ("账号1", "7711274679440490497"),
    ("账号1-广告组1", "7693156540442001428"),
    ("账号1-广告组2", "7711274947108225045"),
    ("账号1-广告组3", "7711274893148438548"),
    ("账号1-广告组4", "7711274846971068436"),
    ("账号1-广告组5", "7711274819148529685"),
    ("账号1-广告组6", "7711274809216303124"),
    ("账号1-广告组7", "7711274698587406357"),
    ("账号1-广告组8", "7711274571034935316"),
]


def main():
    out = {}
    with sync_playwright() as pw:
        for name, aid in GROUPS:
            r = probe_one(pw, name, aid)
            out[name] = r
            print(json.dumps({name: r}, ensure_ascii=False), flush=True)
            time.sleep(12)
    with open("probe8_all9_ads.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved probe8_all9_ads.json")


def probe_one(pw, name, aid):
    ctx = core.launch_context(pw, "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1", headless=True)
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
        caps = {"pages": set(), "rows": [], "total": None}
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
                n = btns.count()
                for i in range(n):
                    t = (btns.nth(i).inner_text() or "").strip()
                    if t == str(pn):
                        try:
                            btns.nth(i).click()
                            clicked = True
                        except Exception:
                            pass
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
        abnormal = []
        for r in rows:
            st = r.get("status")
            au = r.get("aggregative_audit_result")
            if st == 0 and au == 1:
                continue  # 正常
            abnormal.append({
                "ad_id": str(r.get("ad_id") or ""),
                "ad_name": str(r.get("ad_name") or r.get("name") or r.get("ad_title") or "")[:120],
                "status": st,
                "audit": au,
                "creative_video_name": str(r.get("creative_video_name") or "")[:300],
                "row_keys": sorted([k for k in r.keys()])[:60],
            })
        return {
            "captured": bool(rows) or caps.get("total") is not None,
            "pages": sorted(caps["pages"]),
            "total": caps.get("total"),
            "rows_collected": len(rows),
            "status_dist": dict(stat),
            "audit_dist": dict(audit),
            "abnormal_count": len(abnormal),
            "abnormal": abnormal[:80],
            "url_after": cur,
        }
    finally:
        ctx.close()


if __name__ == "__main__":
    main()
