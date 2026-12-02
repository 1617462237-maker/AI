# -*- coding: utf-8 -*-
"""真实删除：删除 GL_10813 拒审广告引用的违规素材（related=0）。

已验证跑通：probe43 成功删除 L300-06.mp4_01001145。
关键修正：弹窗「确定」按钮必须用 Playwright locator + :visible 过滤
（页面残留多个历史弹窗 DOM，document.querySelectorAll 会误点隐藏按钮）。

安全边界：
- 只操作「素材管理页」的视频素材，绝不触碰广告/广告组/广告系列页面。
- 只删 GL_10813 引用名单内的素材。
- M180-09.mp4_01001049 不在名单内，明确跳过。
- 每波删除前截图留证；监听删除 API 请求核对 ids。

本轮：L300-06 已删。Wave1 = 第1页 19 个（ORIG-02~10 + S60-01~10），
Wave2 = 前移后第1页 19 个（L300-01~05,07~10 + M180-01~08,10 + ORIG-01）。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from tiktok_browser_cleaner import load_accounts, launch_context
from playwright.sync_api import sync_playwright

OUT_DIR = Path("C:/Users/HP/.workbuddy/tiktok-cleaner")
REPORT = OUT_DIR / "reports/delete_gl10813_v2.txt"
SHOT_DIR = OUT_DIR / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

WAVE1_NAMES = [
    "ORIG-02.mp4_01001123", "ORIG-03.mp4_01001125", "ORIG-04.mp4_01001125",
    "ORIG-05.mp4_01001125", "ORIG-06.mp4_01001125", "ORIG-07.mp4_01001125",
    "ORIG-08.mp4_01001125", "ORIG-09.mp4_01001125", "ORIG-10.mp4_01001125",
    "S60-01.mp4_01001125", "S60-02.mp4_01001125", "S60-03.mp4_01001125",
    "S60-04.mp4_01001125", "S60-05.mp4_01001125", "S60-06.mp4_01001123",
    "S60-07.mp4_01001125", "S60-08.mp4_01001125", "S60-09.mp4_01001125",
    "S60-10.mp4_01001125",
]
WAVE2_NAMES = [
    "L300-01.mp4_01001049", "L300-02.mp4_01001049", "L300-03.mp4_01001049",
    "L300-04.mp4_01001049", "L300-05.mp4_01001049", "L300-07.mp4_01001049",
    "L300-08.mp4_01001049", "L300-09.mp4_01001049", "L300-10.mp4_01001049",
    "M180-01.mp4_01001049", "M180-02.mp4_01001049", "M180-03.mp4_01001049",
    "M180-04.mp4_01001049", "M180-05.mp4_01001049", "M180-06.mp4_01001049",
    "M180-07.mp4_01001049", "M180-08.mp4_01001049", "M180-10.mp4_01001049",
    "ORIG-01.mp4_01001049",
]

NAME_TO_ID = {
    "L300-01.mp4_01001049": "7713997718956965906", "L300-02.mp4_01001049": "7713997724581117970",
    "L300-03.mp4_01001049": "7713997725452288052", "L300-04.mp4_01001049": "7713997750904635398",
    "L300-05.mp4_01001049": "7713997728653148178", "L300-07.mp4_01001049": "7713997720599707666",
    "L300-08.mp4_01001049": "7713997732508237831", "L300-09.mp4_01001049": "7713997772760186898",
    "L300-10.mp4_01001049": "7713997726540169234",
    "M180-01.mp4_01001049": "7713997712983687186", "M180-02.mp4_01001049": "7713997729588035602",
    "M180-03.mp4_01001049": "7713997720600051730", "M180-04.mp4_01001049": "7713997720667324424",
    "M180-05.mp4_01001049": "7713997714950275080", "M180-06.mp4_01001049": "7713997712458612754",
    "M180-07.mp4_01001049": "7713997707816812545", "M180-08.mp4_01001049": "7713997743690055687",
    "M180-10.mp4_01001049": "7713997731900063752", "ORIG-01.mp4_01001049": "7713997714950406152",
    "ORIG-02.mp4_01001123": "7713997700208328712", "ORIG-03.mp4_01001125": "7713997707816878081",
    "ORIG-04.mp4_01001125": "7713997701620908050", "ORIG-05.mp4_01001125": "7713997698513240072",
    "ORIG-06.mp4_01001125": "7713997770704846866", "ORIG-07.mp4_01001125": "7713997713406377991",
    "ORIG-08.mp4_01001125": "7713997689827049480", "ORIG-09.mp4_01001125": "7713997689412042753",
    "ORIG-10.mp4_01001125": "7713997691840544775",
    "S60-01.mp4_01001125": "7713997774064517127", "S60-02.mp4_01001125": "7713997743894691847",
    "S60-03.mp4_01001125": "7713997742310146100", "S60-04.mp4_01001125": "7713997752641060882",
    "S60-05.mp4_01001125": "7713997730298429458", "S60-06.mp4_01001123": "7713997746357518344",
    "S60-07.mp4_01001125": "7713997781963653127", "S60-08.mp4_01001125": "7713997754293010450",
    "S60-09.mp4_01001125": "7713997773064355858", "S60-10.mp4_01001125": "7713997776947445768",
}

buf = []
delete_events = []


def w(*a):
    s = " ".join(str(x) for x in a)
    buf.append(s)
    print(s, flush=True)


def get_row_checkboxes(page):
    cbs = page.locator("input[type=checkbox]")
    out = []
    for i in range(cbs.count()):
        try:
            b = cbs.nth(i).bounding_box()
            if b and b["width"] > 0 and b["x"] < 500 and cbs.nth(i).is_visible():
                out.append((i, b["y"] + b["height"] / 2, b))
        except Exception:
            pass
    return out


def pick_checkbox_by_text(page, name):
    loc = page.get_by_text(name, exact=False)
    if loc.count() == 0:
        return False
    bb = loc.first.bounding_box()
    if not bb:
        return False
    ty = bb["y"] + bb["height"] / 2
    rows = get_row_checkboxes(page)
    if not rows:
        return False
    best = min(rows, key=lambda x: abs(x[1] - ty))
    i, cy, box = best
    if abs(cy - ty) > 60:
        w(f"  !! 警告: {name} 文本 y={ty:.0f} 与最近 checkbox y={cy:.0f} 偏差大")
    page.locator("input[type=checkbox]").nth(i).click()
    return True


def click_toolbar_delete(page):
    return page.evaluate(
        """() => {
            const els = Array.from(document.querySelectorAll('KS-BUTTON-922'));
            const t = els.find(e => (e.innerText || '').trim() === '删除');
            if (!t) return false;
            if (t.shadowRoot) {
                const b = t.shadowRoot.querySelector('button');
                if (b && !b.disabled) { b.click(); return true; }
                return false;
            }
            t.click(); return true;
        }"""
    )


def modal_visible(page):
    try:
        return page.locator(".modal__overlay:visible").count() > 0
    except Exception:
        return False


def click_confirm(page):
    """点击当前可见弹窗里的「确定」。"""
    confirm = page.locator(".modal__footer KS-BUTTON-922:visible", has_text="确定")
    n = confirm.count()
    w(f"可见确定按钮: {n} 个")
    if n == 0:
        return False
    confirm.first.click(timeout=15000)
    return True


def run_wave(page, names, tag, shot_prefix):
    w(f"===== {tag}: 目标 {len(names)} 个 =====")
    ok, fail = [], []
    for n in names:
        if pick_checkbox_by_text(page, n):
            ok.append(n)
        else:
            fail.append(n)
        time.sleep(0.5)
    w(f"勾选成功 {len(ok)} 个, 失败 {len(fail)} 个")
    if fail:
        w("勾选失败名单:", fail)
    if not ok:
        w(f"{tag} 没有可勾选素材，跳过删除")
        return False

    shot_pre = str(SHOT_DIR / f"{shot_prefix}_selected.png")
    page.screenshot(path=shot_pre)
    w("勾选后截图 ->", shot_pre)

    if not click_toolbar_delete(page):
        w("!! 点击删除失败")
        return False
    time.sleep(4)

    if not modal_visible(page):
        w("!! 删除确认弹窗未出现")
        page.screenshot(path=str(SHOT_DIR / f"{shot_prefix}_no_modal.png"))
        return False
    shot_modal = str(SHOT_DIR / f"{shot_prefix}_modal.png")
    page.screenshot(path=shot_modal)
    w("弹窗截图 ->", shot_modal)

    if not click_confirm(page):
        w("!! 未找到可见确定按钮")
        return False
    w("已点击「确定」")
    time.sleep(18)

    # 等待弹窗关闭
    for _ in range(10):
        if not modal_visible(page):
            w("弹窗已关闭")
            break
        time.sleep(3)

    # 重载验证
    page.reload(wait_until="domcontentloaded", timeout=90000)
    time.sleep(12)
    body = page.evaluate("() => document.body.innerText")
    remain = [n for n in names if n in body]
    w(f"重载后仍存在的目标素材: {len(remain)} 个")
    if remain:
        w("  !! 剩余:", remain)
    else:
        w(f"{tag} 全部 {len(names)} 个已从列表消失")
    shot_after = str(SHOT_DIR / f"{shot_prefix}_after.png")
    page.screenshot(path=shot_after)
    return True


def main():
    accs, _ = load_accounts()
    acc = next((a for a in accs if a.get("name") == "账号1"), None)
    aid = str(acc.get("advertiser_id"))
    profile = acc.get("profile")
    base = "https://ads.tiktok.com"

    with sync_playwright() as pw:
        ctx = launch_context(pw, profile, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def on_req(req):
            if req.method == "POST" and "material/video/delete" in req.url:
                delete_events.append({"type": "req", "post": (req.post_data or "")[:600]})

        def on_resp(resp):
            if resp.request.method == "POST" and "material/video/delete" in resp.url:
                try:
                    body = resp.text()[:600]
                except Exception:
                    body = "<no body>"
                delete_events.append({"type": "resp", "status": resp.status, "body": body})

        page.on("request", on_req)
        page.on("response", on_resp)

        url = f"{base}/i18n/creative-library/own/video?aadvid={aid}"
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        for _ in range(60):
            time.sleep(1)
            if "creative-library" in page.url and "/i18n/login" not in page.url:
                break
        time.sleep(12)

        w("########## Wave 1（第1页 19 个）##########")
        ok1 = run_wave(page, WAVE1_NAMES, "Wave1(ORIG+S60)", "delete_v2_wave1")
        w("Wave1 结果:", "成功" if ok1 else "未完成/失败")
        w("=== 删除 API 记录 ===")
        for e in delete_events:
            w(json.dumps(e, ensure_ascii=False))
        delete_events.clear()

        w("########## Wave 2（前移后第1页 19 个）##########")
        ok2 = run_wave(page, WAVE2_NAMES, "Wave2(L300+M180+ORIG01)", "delete_v2_wave2")
        w("Wave2 结果:", "成功" if ok2 else "未完成/失败")
        w("=== 删除 API 记录 ===")
        for e in delete_events:
            w(json.dumps(e, ensure_ascii=False))

        # 最终验证
        page.reload(wait_until="domcontentloaded", timeout=90000)
        time.sleep(12)
        all_names = WAVE1_NAMES + WAVE2_NAMES
        body = page.evaluate("() => document.body.innerText")
        remain = [n for n in all_names if n in body]
        w("========== 最终验证 ==========")
        w(f"本轮 {len(all_names)} 个目标素材中仍存在的: {len(remain)} 个")
        if remain:
            w("剩余名单:", remain)
        else:
            w("本轮全部目标素材已从列表中消失")
        w(f"L300-06（上轮已删）仍在: {'L300-06.mp4_01001145' in body}")
        page.screenshot(path=str(SHOT_DIR / "delete_v2_final.png"))

        REPORT.write_text("\n".join(buf), encoding="utf-8")
        w("DONE ->", str(REPORT))


if __name__ == "__main__":
    main()
