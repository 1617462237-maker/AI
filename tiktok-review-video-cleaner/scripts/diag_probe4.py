# -*- coding: utf-8 -*-
"""探针4：G8 素材库第1页实测 force-click 勾选 → 删除按钮是否点亮（不真删，测完取消勾选）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tiktok_browser_cleaner as core
from playwright.sync_api import sync_playwright

G8 = "7711274571034935316"
NAME = "L300-06.mp4_01001125"


def main():
    accounts, _ = core.load_accounts()
    acc = next(a for a in accounts if a.get("advertiser_id") == G8)
    with sync_playwright() as pw:
        ctx = core.launch_context(pw, acc.get("profile"), headless=True)
        page = ctx.new_page()
        try:
            aid = acc["advertiser_id"]
            page.goto(f"https://ads.tiktok.com/i18n/creative-library/own/video?aadvid={aid}",
                      wait_until="domcontentloaded", timeout=90000)
            deadline = time.time() + 45
            while time.time() < deadline:
                page.wait_for_timeout(1000)
                if "creative-library" in page.url and "/i18n/login" not in page.url:
                    break
            page.wait_for_timeout(8000)
            loc = page.get_by_text(NAME, exact=False)
            print(f"[1] get_by_text({NAME!r}) count={loc.count()}")
            print(f"[2] 删除按钮初始: {core.toolbar_delete_state(page)}")
            ok = core.pick_row_checkbox_by_text(page, NAME)
            print(f"[3] pick_row_checkbox_by_text 返回: {ok}")
            page.wait_for_timeout(2000)
            st = core.toolbar_delete_state(page)
            print(f"[4] 勾选后删除按钮: {st}")
            cbs = page.locator("input[type=checkbox]")
            checked = []
            for i in range(cbs.count()):
                try:
                    if cbs.nth(i).is_checked():
                        checked.append(i)
                except Exception:
                    pass
            print(f"[5] checked 的 checkbox 索引: {checked}")
            # 勾选框坐标处的元素是什么
            at = page.evaluate(
                """() => {
                    const els = document.querySelectorAll('KS-TABLE-922');
                    if (!els.length) return 'no-table';
                    const t = els[els.length - 1];
                    const r = t.getBoundingClientRect();
                    return {count: els.length, rect: {x: r.x, y: r.y, w: r.width, h: r.height}};
                }""")
            print(f"[6] KS-TABLE-922 信息: {at}")
            try:
                page.screenshot(path=str(Path(__file__).parent / "probe4_checked.png"))
            except Exception:
                pass
            # 取消勾选（再点一次同一 checkbox）
            cbs = page.locator("input[type=checkbox]")
            for i in checked:
                try:
                    cbs.nth(i).click(force=True, timeout=5000)
                except Exception as e:
                    print(f"[7] 取消勾选 cb[{i}] 异常: {e}")
            page.wait_for_timeout(1500)
            print(f"[8] 取消后删除按钮: {core.toolbar_delete_state(page)}")
        finally:
            ctx.close()


if __name__ == "__main__":
    main()
