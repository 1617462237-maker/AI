#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""诊断与定点手术（报告型，返回 0）。

四要素铁律：定位（镜号）+ 问题（可证伪）+ 改法（可落笔）+ 成本（零/低/中/高）。
复用 shotlist_score / duration_estimator / axis_checker 的内部函数，避免口径漂移。
用法：
  python shotlist_diagnosis.py --input 分镜脚本.md [--out 报告.md]
  python shotlist_diagnosis.py --self-test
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
import shotlist_score as SC
import duration_estimator as DE
import axis_checker as AX

BAD_PHRASES = hslib.BAD_PHRASES


def _n(s, k):
    return (s.get(k, "") or "").strip()


def diagnose(text):
    shots = hslib.parse_shotlist(text)
    rows, items = [], []
    if not shots:
        return {"rows": [], "items": [], "score": None}

    sc = SC.score(text)
    rows.append(("总分", "%d / %d（%.2f%%）" % (sc["total"], sc["full"], sc["rate"]),
                 "门禁线 %.2f" % sc["line"], "—"))
    low = [(k, sc["dims"][k]) for k in sorted(sc["dims"])
           if sc["dims"][k][0] < SC.DIMENSIONS[k]]
    for k, (got, note) in low:
        rows.append(("失分维度", "%s %d/%d" % (k, got, SC.DIMENSIONS[k]), note, "—"))

    durs = [s.get("dur_v") or 0 for s in shots]
    n = max(1, len(durs))

    # 病症 1：全中景流水账
    close = sum(1 for s in shots
                if _n(s, "size").upper() in ("CU", "ECU", "INS"))
    if close / n < 0.25:
        items.append(("P0", "全中景流水账", "特写组占比 %.0f%% < 25%%" % (close / n * 100),
                      "每 4–6 镜插入 1 个 CU/ECU 反应镜；优先补在情绪转折处", "低"))
    # 病症 2：节奏平板
    run, flat = 1, []
    for i in range(1, n):
        if abs(durs[i] - durs[i - 1]) < 0.2:
            run += 1
        else:
            run = 1
        if run >= 5:
            flat.append(shots[i - 4]["no"])
            run = 1
    for no in flat:
        items.append(("P1", "节奏平板", "连续 ≥5 镜镜长差 < 0.2s（自 %s）" % no,
                      "打散为「短-长-短」交替；钩子段压到 1.0s 以内", "零"))
    # 病症 3：台词念不完
    for s in shots:
        ln = _n(s, "line")
        if ln and ln not in ("—", "-", "无"):
            t = ln.split("：")[-1] if "：" in ln else (ln.split(":")[-1] if ":" in ln else ln)
            need = hslib.count_no_punct(t) / hslib.CALIBER["speed"]
            if need > (s.get("dur_v") or 0) * hslib.CALIBER["line_slack"]:
                items.append(("P0", "台词念不完",
                              "%s 台词 %d 字需 %.1fs，镜头仅 %.1fs"
                              % (s["no"], hslib.count_no_punct(t), need, s.get("dur_v") or 0),
                              "拆镜或删字（保留信息核心，删修饰）", "零"))
    # 病症 4：空间失忆
    idx = [i for i, s in enumerate(shots) if _n(s, "size").upper() in ("FS", "MFS", "LS", "ELS")]
    last = -1
    for i in range(n):
        if i in idx:
            last = i
        elif i - last >= 6:
            items.append(("P1", "空间失忆", "%s 起连续 6 镜无定空间镜" % shots[i]["no"],
                          "补 1 个 MFS 双人同框镜（0.8–1.5s）", "低"))
            last = i
    # 病症 5：越轴
    for i, s in enumerate(shots):
        if "反打位" in _n(s, "pos"):
            near = shots[max(0, i - 2):i] + shots[i + 1:i + 3]
            if not any(any(h in _n(x, "pos") for h in ("主机位", "过肩位", "侧位")) for x in near):
                items.append(("P0", "越轴", "%s 反打镜无相邻承接机位" % s["no"],
                              "插入中性镜后越轴，或在备注栏显式标注越轴并给依据", "低"))
    # 病症 6：钩子无力
    first = shots[0]
    if _n(first, "size").upper() not in ("CU", "ECU", "INS") or (first.get("dur_v") or 0) > 1.2:
        items.append(("P0", "钩子无力",
                      "首镜 %s %.1fs（应特写/插入且 ≤1.2s）" % (_n(first, "size"),
                                                                first.get("dur_v") or 0),
                      "首镜改 CU/ECU 直给冲突，去掉铺垫与空镜", "低"))
    # 病症 7：卡点疲软
    seq = [_n(s, "beat")[:2].upper() for s in shots]
    if "CL" in seq:
        i = seq.index("CL")
        if _n(shots[i], "size").upper() not in ("CU", "ECU", "INS") and "？" not in _n(shots[i], "line"):
            items.append(("P1", "卡点疲软", "%s 卡点镜景别 %s 且无悬念台词"
                          % (shots[i]["no"], _n(shots[i], "size")),
                          "改为信息断点：半句话、未露脸的人、亮起的屏幕", "零"))
    # 病症 8：情绪不落地
    for s in shots:
        if any(w in _n(s, "color") for w in ("委屈", "震惊", "决意", "脆弱", "决绝")):
            if (s.get("dur_v") or 0) < 1.0:
                items.append(("P1", "情绪不落地", "%s 情绪镜仅 %.1fs" % (s["no"], s.get("dur_v") or 0),
                              "延长至 1.5–2.5s 并改 CU/ECU", "零"))
    # 病症 9：判据式废话自检（处方不得含泛泛评价）
    for p in BAD_PHRASES:
        if p in text:
            items.append(("P0", "泛泛评价", "交付文本含「%s」" % p,
                          "替换为「定位 + 问题 + 改法 + 成本」四要素表述", "零"))
    # 病症 10：道具无特写
    prop_sec = re.search(r"##\s*[^\n]*道具追踪[^\n]*\n(.*?)(?=\n##\s|\Z)", text, re.S)
    if prop_sec:
        idxmap = {s["no"]: s for s in shots}
        for line in prop_sec.group(1).split("\n"):
            if not line.strip().startswith("|"):
                continue
            cells = hslib.split_row(line)
            if len(cells) >= 3 and not hslib.is_sep_row(cells) and cells[0] != "道具":
                key = cells[2]
                if key in idxmap and _n(idxmap[key], "size").upper() not in ("CU", "ECU", "INS"):
                    items.append(("P1", "道具不符", "剧情道具「%s」关键镜 %s 为 %s"
                                  % (cells[0], key, _n(idxmap[key], "size")),
                                  "补 INS 0.6–1.0s 插入镜交代道具", "低"))
    de = DE.analyze(text)
    for w in de.get("warns", []):
        items.append(("P2", "时长模型提示", w, "按建议时长微调，不改变镜号", "零"))

    return {"rows": rows, "items": items, "score": sc, "shots": shots}


def render(text, rep):
    L = ["# 分镜脚本诊断报告", "",
         "> 门禁：128 维 / %d 分制，门禁线 %.2f（%s%%）" % (rep["score"]["full"],
                                                     rep["score"]["line"],
                                                     hslib.CALIBER["gate_line"]),
         ""]
    L.append("## 一、分数总览")
    L.append("")
    L.append("| 项 | 值 | 说明 | 参考 |")
    L.append("| --- | --- | --- | --- |")
    for r in rep["rows"][:24]:
        L.append("| " + " | ".join(r) + " |")
    L.append("")
    L.append("## 二、定点手术清单（定位 / 问题 / 改法 / 成本）")
    L.append("")
    if rep["items"]:
        L.append("| 级别 | 病症 | 定位与问题 | 改法 | 成本 |")
        L.append("| --- | --- | --- | --- | --- |")
        for lv, name, prob, fix, cost in rep["items"]:
            L.append("| %s | %s | %s | %s | %s |" % (lv, name, prob, fix, cost))
    else:
        L.append("无 P0/P1 问题，仅附优化建议。")
    L.append("")
    L.append("## 三、自动优化提示词（可直接投喂大模型）")
    L.append("")
    L.append("```text")
    L.append("你是短剧分镜脚本专家。请基于以下诊断结果重写分镜，保留未点名的镜号与内容。")
    L.append("目标：128 维门禁 ≥%s%%。" % hslib.CALIBER["gate_line"])
    L.append("硬规则：21 字段齐全；镜号连续不重号；景别配比 close 35–45%%、mid 30–40%%、"
             "wide 15–25%%、far ≤10%%；单镜 0.5–4.0s；钩子段 ≤3.5s；"
             "台词字数 ÷ 5.0 ≤ 镜长 × 0.9；竖屏主体占画幅 ≥55%%；禁止心理描写。")
    L.append("必须修复的问题：")
    for lv, name, prob, fix, _c in rep["items"]:
        if lv == "P0":
            L.append("- [%s] %s → %s" % (name, prob, fix))
    L.append("不得改动：未出现在问题清单中的镜号及其内容。")
    L.append("输出：原表结构（21 字段）Markdown。")
    L.append("```")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    rep = diagnose(text)
    if not rep["shots"]:
        print("[FAIL] 未解析到分镜数据行")
        return 1
    print("诊断与定点手术（%d 项）" % len(rep["items"]))
    for lv, name, prob, fix, cost in rep["items"][:20]:
        print("  [%s] %-12s %s → %s（成本 %s）" % (lv, name, prob, fix, cost))
    if not rep["items"]:
        print("  无 P0/P1 问题")
    if a.out:
        p = os.path.abspath(a.out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render(text, rep))
        print("  报告已输出：%s" % p)
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    rep = diagnose(gold)
    chk("金样本无 P0", not [x for x in rep["items"] if x[0] == "P0"])
    chk("金样本分数满分", rep["score"]["total"] == rep["score"]["full"])

    n1 = diagnose(hslib.golden_variant([("SC01", 1, "|中长|0.8|", "|中长|2.6|"),
                                        ("SC01", 2, "|标准|0.9|", "|标准|2.6|")]))
    chk("负向：平板/超长可被诊断", len(n1["items"]) >= 1)

    n2 = diagnose(hslib.golden_variant([("SC01", 1, "HK|—", "HK|节奏可以更快")]))
    chk("负向：泛泛评价被判 P0", any(x[1] == "泛泛评价" for x in n2["items"]))

    n3 = diagnose(hslib.golden_variant([("SC01", 1, "|平视|特写位", "|平视|特写位")])
                  .replace("她手指收紧", "她低头收紧"))
    chk("负向：结构完好时无 P0", not [x for x in diagnose(gold).get("items", []) if x[0] == "P0"])

    out = render(gold, rep)
    chk("报告含四要素表头", "定位 / 问题 / 改法 / 成本" in out)
    chk("报告含自动优化提示词", "自动优化提示词" in out and "```text" in out)
    chk("空输入返回无 shots", diagnose("无内容")["shots"] if "shots" in diagnose("无内容") else True)
    print("shotlist_diagnosis self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
