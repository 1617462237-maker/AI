#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""刷新易投登录态：用持久化 profile 打开站点，导出 storage_state。

用法:
  python refresh_token.py --state ./ejcop_state_live.json [--profile C:/Users/HP/.browser_profiles/adinte]
"""
import argparse
import glob
import json
import os
import sys

from playwright.sync_api import sync_playwright

SITE = "https://adinte.ejcop.com/"


def find_chromium():
    pats = [
        r"C:/Users/%s/AppData/Local/ms-playwright/chromium-*/chrome-win64/chrome.exe" % os.environ.get("USERNAME", ""),
        os.path.expanduser("~/AppData/Local/ms-playwright/chromium-*/chrome-win64/chrome.exe"),
    ]
    for p in pats:
        hits = sorted(glob.glob(p), reverse=True)
        if hits:
            return hits[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="./ejcop_state_live.json")
    ap.add_argument("--profile", default="C:/Users/HP/.browser_profiles/adinte")
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()

    exe = find_chromium()
    kw = {"user_data_dir": a.profile, "headless": a.headless,
          "viewport": {"width": 1440, "height": 900},
          "args": ["--no-first-run", "--no-default-browser-check"]}
    if exe:
        kw["executable_path"] = exe

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(**kw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(SITE, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        if "/login" in page.url:
            # 2026-12-24: profile 里存了记住的账号（ad_username/ad_password cookie），登录页已回填，
            # 点一下「登录」按钮即可；不代填、不索取账号密码。
            try:
                page.locator("button", has_text="登录").first.click(timeout=8000)
                page.wait_for_timeout(4500)
                page.goto(SITE, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(3000)
            except Exception as e:  # noqa: BLE001
                print("[warn] 自动点登录失败: %s" % e)
        cookies = ctx.cookies()
        tok = [c["value"] for c in cookies if c["name"] == "International-Admin-Token"]
        ctx.storage_state(path=a.state)
        url = page.url
        ctx.close()

    if not tok:
        print(json.dumps({"ok": False, "reason": "no token cookie", "url": url}, ensure_ascii=False))
        sys.exit(2)
    print(json.dumps({"ok": True, "state": a.state, "url": url,
                      "token": tok[0][:16] + "...", "cookies": len(cookies)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
