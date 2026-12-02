# -*- coding: utf-8 -*-
"""probe9: 9 个账号「拒审 + 卡审」广告引用素材的全量扫描统计（只读，不删除）。

判定扩大：status==41 或 audit==3 → 拒审；status==2 或 audit==2 → 卡审。
素材匹配沿用核心段包含匹配；related_creative_nums==0 才算可删目标。
输出：每个账号的 拒审/卡审 广告数、引用素材名数、素材库命中候选数、可删目标数。
"""
import json
import sys
import time

sys.path.insert(0, ".")
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

GROUPS = [
    ("账号1", "7711274679440490497"),
    # ("账号1-广告组1", "7693156540442001428"),
    # ("账号1-广告组2", "7711274947108225045"),
    # ("账号1-广告组3", "7711274893148438548"),
    ("账号1-广告组4", "7711274846971068436"),
    ("账号1-广告组5", "7711274819148529685"),
    ("账号1-广告组6", "7711274809216303124"),
    ("账号1-广告组7", "7711274698587406357"),
    ("账号1-广告组8", "7711274571034935316"),
]

BASE = "https://ads.tiktok.com"


def collect_bad_ads(page, aid):
    """监听 ad/list，收集 拒审+卡审 广告：{素材名小写: [ad_id]}, {ad_id: (ad_name, kind)}"""
    names, ad_map = {}, {}
    pages_seen = set()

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
        pages_seen.add(p.get("page") or 1)
        for row in j.get("data", {}).get("table", []):
            st, au = row.get("status"), row.get("aggregative_audit_result")
            if st == 41 or au == 3:
                kind = "rejected"
            elif st == 2 or au == 2:
                kind = "stuck"
            else:
                continue
            ad_id = str(row.get("ad_id") or "")
            ad_name = str(row.get("ad_name") or row.get("name") or row.get("ad_title") or ad_id)
            if ad_id:
                ad_map[ad_id] = (ad_name, kind)
            for part in str(row.get("creative_video_name") or "").split(","):
                part = part.strip().lower()
                if part:
                    names.setdefault(part, []).append(ad_id)

    page.on("response", on_resp)
    try:
        page.reload(wait_until="domcontentloaded", timeout=90000)
        deadline = time.time() + 45
        while time.time() < deadline and not pages_seen:
            page.wait_for_timeout(1000)
        page.wait_for_timeout(6000)
        for pn in range(2, 12):
            clicked = False
            btns = page.locator("div.pager ks-button-922")
            for i in range(btns.count()):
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
            while time.time() < d2 and pn not in pages_seen:
                page.wait_for_timeout(1000)
    finally:
        page.remove_listener("response", on_resp)
    return names, ad_map


def probe_one(pw, name, aid):
    ctx = core.launch_context(pw, "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1", headless=True)
    try:
        page = ctx.new_page()
        page.goto(core.creative_url(BASE, aid), wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(8000)
        cur = page.url
        if "chrome-error" in cur:
            return {"error": "chrome-error 风控"}
        if "/i18n/login" in cur:
            return {"error": "登录页（登录态失效）"}
        names, ad_map = collect_bad_ads(page, aid)
        n_rej = sum(1 for v in ad_map.values() if v[1] == "rejected")
        n_stk = sum(1 for v in ad_map.values() if v[1] == "stuck")
        if not names:
            return {"captured": True, "rejected_ads": n_rej, "stuck_ads": n_stk,
                    "ref_names": 0, "matched": 0, "target": 0, "in_use": 0,
                    "ad_names": {k: v[0] for k, v in ad_map.items()}}
        # 素材库收集
        page.goto(f"{BASE}/i18n/creative-library/own/video?aadvid={aid}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        materials = core.collect_material_pages(page)
        matched = []
        for m in materials:
            nm = (m.get("material_name") or "").strip()
            if core.material_matches_rejected(nm, names):
                matched.append((nm, m.get("related_creative_nums")))
        target = [nm for nm, r in matched if r in ("0", "0.0")]
        in_use = [nm for nm, r in matched if r not in ("0", "0.0")]
        return {"captured": True,
                "rejected_ads": n_rej, "stuck_ads": n_stk,
                "ref_names": len(names),
                "materials": len(materials),
                "matched": len(matched),
                "target": len(target),
                "in_use": len(in_use),
                "target_samples": target[:15],
                "in_use_samples": in_use[:5],
                "ad_names": {k: v[0] for k, v in ad_map.items()}}
    finally:
        ctx.close()


def main():
    out = {}
    with sync_playwright() as pw:
        for name, aid in GROUPS:
            r = probe_one(pw, name, aid)
            out[name] = r
            print(json.dumps({name: r}, ensure_ascii=False), flush=True)
            time.sleep(10)
    with open("probe9_stuck_scan.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved probe9_stuck_scan.json")


if __name__ == "__main__":
    main()
