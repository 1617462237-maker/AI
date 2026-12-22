# -*- coding: utf-8 -*-
"""易创 token 自动续期：用 .env 里的账号密码换 JWT，写入 ec_probe/token.txt 和 ~/.workbuddy/mcp.json。

用法：
    python refresh_ec_token.py                 # 续期并写回（默认路径）
    python refresh_ec_token.py --check         # 只探活当前 token，不续期
    python refresh_ec_token.py --base https://ec.adsl.cn/prod-api

规则：
- 不打印密码、不打印完整 JWT；
- 登录失败（如密码错）不循环重试，直接报 msg；
- 写入前先备份 mcp.json（.bak）。
"""
import argparse, json, os, shutil, sys, urllib.request

ENV = r"C:\Users\HP\.workbuddy\skills\e-create-mcp\assets\tools\易创\.env"
SKILL_SCRIPTS = r"C:\Users\HP\.workbuddy\skills\e-create-mcp\scripts"
TOKEN_TXT = r"C:\Users\HP\WorkBuddy\spaces\2026_11_27_14-39-00\ec_probe\token.txt"
MCP_JSON = r"C:\Users\HP\.workbuddy\mcp.json"
DEFAULT_BASE = "https://ec.adsl.cn/prod-api"


def read_env(path=ENV):
    d = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d


def login(base, user, pwd):
    req = urllib.request.Request(
        base.rstrip("/") + "/agent/login",
        data=json.dumps({"username": user, "password": pwd, "rememberMe": True}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    if not d.get("token"):
        raise RuntimeError("登录失败: code=%s msg=%s" % (d.get("code"), d.get("msg")))
    return d["token"]


def write_back(token):
    os.makedirs(os.path.dirname(TOKEN_TXT), exist_ok=True)
    open(TOKEN_TXT, "w", encoding="utf-8").write(token)
    if os.path.exists(MCP_JSON):
        shutil.copy2(MCP_JSON, MCP_JSON + ".bak")
        m = json.load(open(MCP_JSON, encoding="utf-8"))
        n = 0
        for k, v in (m.get("mcpServers") or {}).items():
            s = json.dumps(v, ensure_ascii=False)
            if "ec.adsl.cn" in s and "Bearer" in s:
                v["headers"] = v.get("headers") or {}
                v["headers"]["Authorization"] = "Bearer " + token
                n += 1
        json.dump(m, open(MCP_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("mcp.json updated servers:", n)
    print("token.txt written, len:", len(token))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    env = read_env()
    base = a.base or env.get("EC_BASE") or DEFAULT_BASE
    if a.check:
        tok = open(TOKEN_TXT, encoding="utf-8").read().strip() if os.path.exists(TOKEN_TXT) else ""
        if not tok:
            print("no token.txt"); return
        req = urllib.request.Request(base.rstrip("/") + "/getInfo",
                                     headers={"Authorization": "Bearer " + tok})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            print("token alive, user:", (d.get("user") or {}).get("userName"))
        except Exception as e:
            print("token dead:", str(e)[:100])
        return
    user, pwd = env.get("EC_USERNAME"), env.get("EC_PASSWORD")
    if not user or not pwd:
        print("缺少凭据：请填", ENV); return
    tok = login(base, user, pwd)
    write_back(tok)


if __name__ == "__main__":
    main()
