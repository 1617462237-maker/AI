# -*- coding: utf-8 -*-
"""探针3：① 广告组8 checkbox 尺寸/可见性/DOM 顺序 + JS 直点勾选是否点亮删除按钮
② 广告组7 拒审名单片段统计（每片段匹配素材数、rel==0/rel>0 命中分布、示例对）。"""
import json
import re
import sys
import time
from collections import Counter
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
            return
        nm = mats[0]["material_name"]
        loc = page.get_by_text(nm, exact=False)
        ty = None
        if loc.count():
            bb = loc.first.bounding_box()
            ty = bb["y"] + bb["height"] / 2
            print(f"[G8] 文字 {nm[:30]!r} y中心={ty:.0f}")
        cb = page.locator("input[type=checkbox]")
        n = cb.count()
        print(f"[G8] checkbox 总数={n}")
        for i in range(min(n, 25)):
            try:
                b = cb.nth(i).bounding_box()
                vis = cb.nth(i).is_visible()
                print(f"  cb[{i}] bbox={b} visible={vis}")
            except Exception as e:
                print(f"  cb[{i}] 异常 {e}")
        # DOM 顺序结构：checkbox 与 ks-text 的交替顺序（前 40 个）
        order = page.evaluate(
            """() => {
                const els = document.querySelectorAll('input[type=checkbox], ks-text-922');
                return Array.from(els).slice(0, 40).map(e => ({
                    tag: e.tagName,
                    t: (e.innerText || e.value || '').trim().slice(0, 34),
                    cls: (e.className && typeof e.className === 'string')
                        ? e.className.slice(0, 30) : ''
                }));
            }""")
        print("[G8] DOM 顺序（checkbox/ks-text 交替，前40）:")
        for o in order:
            print(f"  <{o['tag']}> t={o['t']!r} cls={o['cls']!r}")
        # JS 直点第 2 个 checkbox（假设 0 是全选），看删除按钮是否点亮
        state_before = core.toolbar_delete_state(page)
        print(f"[G8] 删除按钮初始: {state_before}")
        clicked = page.evaluate(
            """() => {
                const cbs = document.querySelectorAll('input[type=checkbox]');
                if (cbs.length < 2) return 'no-cb';
                cbs[1].click();
                return 'clicked idx1';
            }""")
        print(f"[G8] JS直点: {clicked}")
        page.wait_for_timeout(1500)
        state_after = core.toolbar_delete_state(page)
        print(f"[G8] 删除按钮点击后: {state_after}")
        try:
            page.screenshot(path=str(Path(__file__).parent / "probe3_g8_after_click.png"))
        except Exception:
            pass
        # 再点一次取消，避免影响后续
        page.evaluate("""() => { const cbs = document.querySelectorAll('input[type=checkbox]'); cbs[1] && cbs[1].click(); }""")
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
        rejected_names, ad_map = core.fetch_rejected_ad_video_names(page, aid)
        print(f"[G7] 拒审片段 {len(rejected_names)} 个，广告 {len(ad_map)} 条")
        segs = sorted(rejected_names.keys())
        with open(Path(__file__).parent / "probe3_g7_segments.json", "w", encoding="utf-8") as f:
            json.dump({"segments": segs, "ad_map": ad_map}, f, ensure_ascii=False, indent=1)
        print("[G7] 片段样例（前30）:")
        for s in segs[:30]:
            print(f"  {s!r} -> ads={rejected_names[s]}")
        page.goto(f"https://ads.tiktok.com/i18n/creative-library/own/video?aadvid={aid}",
                  wait_until="domcontentloaded", timeout=90000)
        for _ in range(30):
            page.wait_for_timeout(1000)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        page.wait_for_timeout(5000)
        mats = core.collect_material_pages(page, max_pages=30, collect_all=True)
        print(f"[G7] 素材库全量 {len(mats)} 个")
        # 每片段在全量素材名中的 contains 命中数（只看 len>=4 的片段）
        seg_hits = Counter()
        seg_len = {}
        for m in mats:
            ml = (m["material_name"] or "").strip().lower()
            for s in segs:
                sn = s.strip().strip(".,;:：").lower()
                if len(sn) < 4:
                    continue
                if sn in ml:
                    seg_hits[s] += 1
                    seg_len[s] = len(sn)
        print("[G7] 片段 contains 命中统计（命中数>=3 或 片段过短）:")
        for s, c in seg_hits.most_common():
            if c >= 3:
                print(f"  hit={c:4d} len={seg_len.get(s)} {s[:60]!r}")
        short = [s for s in segs if len(s.strip()) < 4]
        print(f"[G7] 长度<4 的片段 {len(short)} 个: {short[:20]}")
        pure_digit = [s for s in segs if re.fullmatch(r"[\d\s\.\-\u4e00-\u9fff]*", s.strip()) and re.search(r"\d", s)]
        print(f"[G7] 疑似纯数字/日期片段 {len(pure_digit)} 个: {pure_digit[:15]}")
        # rel==0 与 rel>0 命中分布
        rel0_hit, relpos_hit = [], []
        for m in mats:
            ml = (m["material_name"] or "").strip().lower()
            hit_any = any(sn in ml for sn in
                          [s.strip().strip(".,;:：").lower() for s in segs if len(s.strip()) >= 4])
            if not hit_any:
                continue
            if m.get("related_creative_nums") in ("0", "0.0"):
                rel0_hit.append(m["material_name"])
            else:
                relpos_hit.append((m["material_name"], m.get("related_creative_nums")))
        print(f"[G7] contains 命中: rel==0 {len(rel0_hit)} 个 / rel>0 {len(relpos_hit)} 个")
        print("[G7] rel==0 命中样例（前15）:")
        for n in rel0_hit[:15]:
            print(f"  {n}")
        print("[G7] rel>0 命中样例（前10）:")
        for n, r in relpos_hit[:10]:
            print(f"  {n} (rel={r})")
    finally:
        ctx.close()


def main():
    accounts, _ = core.load_accounts()
    g8 = next(a for a in accounts if a.get("advertiser_id") == G8)
    g7 = next(a for a in accounts if a.get("advertiser_id") == G7)
    with sync_playwright() as pw:
        print("===== 广告组8（checkbox 深度）=====")
        probe_g8(pw, g8)
        print()
        print("===== 广告组7（片段匹配统计）=====")
        probe_g7(pw, g7)


if __name__ == "__main__":
    main()
