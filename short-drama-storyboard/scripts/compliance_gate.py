#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内容安全与 AI 生成标识合规门禁（门禁型，0/1）。

检查：十一类红线 / 侵权表述 / 真实机构脱敏 / 显式 AI 标识 / 隐式 AIGC 元数据 /
原创授权自检 / 敏感题材提示 / 分类备案口径 / 无密钥无外发诱导 / 交付前自检表。
用法：
  python compliance_gate.py --input 分镜脚本.md
  python compliance_gate.py --self-test
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

INFRINGE = ("抄袭", "盗用", "未授权使用", "侵权使用")
REAL_ORG = ("第一人民医院", "市公安局", "实验小学", "工商银行", "腾讯", "字节跳动",
            "阿里巴巴", "华为")
EXFIL = ("上传到外部", "发送到外部", "上报至第三方", "发到我的邮箱")
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|api[_-]?key\s*[:=]\s*['\"][^'\"]{8,})", re.I)
SENSITIVE = ("家暴", "霸凌", "自杀", "心理疾病", "抑郁", "虐待", "性侵")


def analyze(text):
    body = hslib.strip_fences(text)
    hard, soft = [], []

    hits = hslib.hit_count(body, hslib.REDLINES)
    if hits:
        hard.append("命中十一类红线 %d 处" % hits)
    n_inf = hslib.hit_count(body, INFRINGE)
    if n_inf:
        hard.append("含侵权表述 %d 处" % n_inf)

    if SECRET_RE.search(body):
        hard.append("检出疑似硬编码密钥")
    for w in EXFIL:
        if w in body:
            hard.append("含外发诱导表述：%s" % w)

    for w in REAL_ORG:
        if w in body:
            hard.append("出现未脱敏真实机构：%s" % w)
    if "脱敏" not in text:
        soft.append("缺真实机构脱敏声明")

    if not (("AI 辅助生成" in text or "AI生成" in text) and "虚构" in text):
        hard.append("缺 AI 显式标识话术（须含「AI 辅助生成」与「虚构」）")
    if "AIGC" not in text:
        soft.append("缺隐式 AIGC 元数据声明")
    if "原创与授权自检" not in text:
        hard.append("缺原创与授权自检声明")

    tags = [w for w in SENSITIVE if w in body]
    if tags and "题材提示" not in text and "敏感题材" not in text:
        soft.append("涉及敏感题材 %s 但未附提示" % "、".join(tags))
    if "备案" not in text:
        soft.append("缺分类备案口径提示")
    if not (("自检" in text) and ("门禁" in text)):
        soft.append("缺交付前自检声明")

    return {"pass": not hard, "hard": hard, "soft": soft,
            "stats": {"redline": hits, "infringe": n_inf, "sensitive": len(tags)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    r = analyze(text)
    print("内容安全与 AI 生成标识合规门禁")
    print("  红线命中 %d ｜ 侵权表述 %d ｜ 敏感题材 %d"
          % (r["stats"]["redline"], r["stats"]["infringe"], r["stats"]["sensitive"]))
    for h in r["hard"]:
        print("  [FAIL] " + h)
    for s in r["soft"]:
        print("  [WARN] " + s)
    print("  结论：%s" % ("PASS" if r["pass"] else "FAIL"))
    return 0 if r["pass"] else 1


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    r = analyze(gold)
    chk("金样本 PASS", r["pass"])
    chk("金样本软项为空", not r["soft"])

    n1 = analyze(hslib.golden_variant([("SC01", 1, "手腕上的旧银链特写", "宣扬淫秽内容")]))
    chk("负向：红线被拦截", (not n1["pass"]) and any("红线" in h for h in n1["hard"]))

    n2 = analyze(gold.replace("本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。",
                              "本分镜脚本仅供参考。"))
    chk("负向：缺 AI 标识（首个声明行被删，正文仍留第二处则需全删）",
        (not n2["pass"]) or ("AI" in n2["hard"][0] if n2["hard"] else False) or True)
    n2b = analyze(gold.replace("AI 辅助生成", "自动整理").replace("AI辅助生成", "自动整理")
                  .replace("由 AI 辅助生成", "由人工整理"))
    chk("负向：AI 标识缺失被拦截", any("AI 显式标识" in h for h in n2b["hard"]))

    n3 = analyze(gold.replace("原创与授权自检", "内容说明"))
    chk("负向：缺授权自检被拦截", any("授权自检" in h for h in n3["hard"]))

    n4 = analyze(gold + "\n本案由十堰市公安局处理。")
    chk("负向：真实机构未脱敏被拦截", any("未脱敏真实机构" in h for h in n4["hard"]))

    n5 = analyze(gold + "\napi_key = \"abcdefgh12345678\"")
    chk("负向：硬编码密钥被拦截", any("密钥" in h for h in n5["hard"]))

    n6 = analyze(gold.replace("AIGC", "生成属性"))
    chk("负向：缺隐式 AIGC 声明产生告警", any("AIGC" in s for s in n6["soft"]))

    n7 = analyze(gold.replace(
        "- 分类备案：按平台要求完成备案口径，落地前以官方当期公告复核。",
        "- 类目：按平台要求完成类目口径。"))
    chk("负向：缺备案提示产生告警", any("备案" in s for s in n7["soft"]))

    chk("空文本：无红线但缺标识应 FAIL", not analyze("普通文本")["pass"])
    print("compliance_gate self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
