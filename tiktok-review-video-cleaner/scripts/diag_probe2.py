# -*- coding: utf-8 -*-
"""探针2：① 广告组8 勾选失败根因（DOM 结构 + checkbox 元素）② 广告组7 全量素材名包含匹配测试。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

G7 = "7711274698587406357"
G8 = "7711274571034935316"


def probe_g8(pw, acc):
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
        page.wait_for_timeout(8000)
        mats = core.collect_material_pages(page, max_pages=20, collect_all=False)
        print(f"[G8] 第一页素材 {len(mats)} 个")
        if not mats:
            print("[G8] 无素材，退出")
            return
        nm = mats[0]["material_name"]
        loc = page.get_by_text(nm, exact=False)
        print(f"[G8] get_by_text({nm!r}) count={loc.count()}")
        if loc.count():
            bb = loc.first.bounding_box()
            print(f"[G8] bounding_box={bb}")
        cb = page.locator("input[type=checkbox]")
        print(f"[G8] input[type=checkbox] count={cb.count()}")
        # 统计 checkbox 相关的其它元素
        for sel in ["[role=checkbox]", "ks-checkbox", ".checkbox", "KS-CHECKBOX", "input[type='checkbox']"]:
            try:
                c = page.locator(sel).count()
                print(f"[G8] locator({sel!r}) count={c}")
            except Exception as e:
                print(f"[G8] locator({sel!r}) 异常 {e}")
        # 行结构：从素材名元素向上找容器
        html = page.evaluate(
            """(nm) => {
                const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                let node;
                while ((node = walker.nextNode())) {
                    if ((node.textContent || '').trim() === nm) {
                        let el = node.parentElement, chain = [];
                        for (let i = 0; i < 6 && el; i++) {
                            const tag = el.tagName;
                            const cls = (el.className && typeof el.className === 'string') ? el.className.slice(0, 60) : '';
                            const html = (el.outerHTML || '').slice(0, 400);
                            chain.push({ tag, cls, html });
                            el = el.parentElement;
                        }
                        return chain;
                    }
                }
                return null;
            }""", nm)
        print("[G8] 素材名元素向上 6 层结构:")
        for i, c in enumerate(html or []):
            print(f"  --- 第 {i} 层: <{c['tag']}> class={c['cls']}")
            print(f"      {c['html']}")
    finally:
        ctx.close()


def probe_g7(pw, acc):
    ctx = core.launch_context(pw, acc.get("profile"), headless=True)
    page = ctx.new_page()
    try:
        aid = acc["advertiser_id"]
        page.goto(core.creative_url("https://ads.tiktok.com", aid),
                  wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(8000)
        names, amap = core.fetch_rejected_ad_video_names(page, aid)
        print(f"[G7] 拒审素材名 {len(names)} 个；广告 {len(amap)} 条")
        page.goto(f"https://ads.tiktok.com/i18n/creative-library/own/video?aadvid={aid}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        mats = core.collect_material_pages(page, max_pages=25, collect_all=True)
        print(f"[G7] 素材库全量收集 {len(mats)} 个")
        names_l = [n.lower() for n in names]
        exact = 0
        contain = 0
        pairs = []
        rel0 = 0
        for m in mats:
            lm = (m["material_name"] or "").strip().lower()
            if m["related_creative_nums"] in ("0", "0.0"):
                rel0 += 1
            if lm in names_l:
                exact += 1
                if len(pairs) < 6:
                    pairs.append(("EXACT", lm))
            else:
                for n in names_l:
                    if lm and (n in lm or lm in n):
                        contain += 1
                        if len(pairs) < 6:
                            pairs.append(("CONTAIN", n, lm))
                        break
        print(f"[G7] 全量: rel==0 素材 {rel0} 个 / 精确匹配 {exact} / 包含匹配 {contain}")
        for p in pairs:
            print(f"    {p}")
        # 打印全量素材名中与 一碗汤/syy 相关或非常规命名的
        odd = [m["material_name"] for m in mats
               if "syy" in (m["material_name"] or "").lower()
               or "碗" in (m["material_name"] or "")
               or "汤" in (m["material_name"] or "")]
        print(f"[G7] 含 syy/碗/汤 的素材名 {len(odd)} 个:")
        for o in odd[:10]:
            print(f"    {o}")
    finally:
        ctx.close()


def main():
    accounts, _ = core.load_accounts()
    by_aid = {a.get("advertiser_id"): a for a in accounts}
    with sync_playwright() as pw:
        print("===== 广告组8（勾选失败根因）=====")
        probe_g8(pw, by_aid[G8])
        time.sleep(60)
        print("===== 广告组7（全量匹配测试）=====")
        probe_g7(pw, by_aid[G7])


if __name__ == "__main__":
    main()
