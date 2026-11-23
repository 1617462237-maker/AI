#!/usr/bin/env python3
"""经验蒸馏引擎（experience_distiller.py）

从真实记忆日志中提炼候选规律，并为每条规律强制附上证据链：
  · 一条规律至少需要 --min-evidence（默认 3）个**不同日期**的真实日志作证据
  · 证据不足的只输出为「候选 · 证据不足」，绝不写成规则（防幻觉硬约束）
  · 脚本只产出报告，不自动改写长期备忘；写入需用户确认后由 Agent 执行

用法：
  python3 experience_distiller.py --memory-dir <记忆目录> [--days 30] [--min-evidence 3]
  python3 experience_distiller.py --memory-dir <目录> --output rules.json
  python3 experience_distiller.py --demo | --selftest

退出码：0 = 正常；2 = 输入问题
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime

from collections import Counter, defaultdict

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
ENTRY_RE = re.compile(r"^\s*[-*]\s+(.*)$")
ENTRY_DATE_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2})\]")
TAG_RE = re.compile(r"#([\w\u4e00-\u9fa5-]+)")
CN_RUN_RE = re.compile(r"[\u4e00-\u9fa5]{4,}")
EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{4,}")
SNIPPET_LEN = 48


def load_entries(memory_dir, days=None):
    """读取记忆目录中的日志条目。"""
    entries = []
    if not os.path.isdir(memory_dir):
        return entries
    for name in sorted(os.listdir(memory_dir)):
        path = os.path.join(memory_dir, name)
        if not os.path.isfile(path) or not name.endswith(".md"):
            continue
        fm = DATE_FILE_RE.match(name)
        file_date = fm.group(1) if fm else None
        with open(path, "r", encoding="utf-8") as fh:
            for i, line in enumerate(fh, 1):
                m = ENTRY_RE.match(line)
                if not m or not m.group(1).strip():
                    continue
                text = m.group(1).strip()
                dm = ENTRY_DATE_RE.search(text)
                entries.append({
                    "file": name,
                    "line": i,
                    "date": dm.group(1) if dm else file_date,
                    "text": text,
                    "tags": TAG_RE.findall(text),
                })
    if days and entries:
        dates = sorted({e["date"] for e in entries if e["date"]})
        if dates:
            cutoff = dates[-1]
            keep = {d for d in dates if _day_diff(cutoff, d) <= days}
            entries = [e for e in entries if e["date"] in keep]
    return entries


def _day_diff(a, b):
    try:
        return abs((datetime.strptime(a, "%Y-%m-%d") - datetime.strptime(b, "%Y-%m-%d")).days)
    except ValueError:
        return 0


def _grams(text):
    """提取用于聚类的中文 4-gram 与英文长词。"""
    grams = set()
    for run in CN_RUN_RE.findall(text):
        for i in range(len(run) - 3):
            grams.add(run[i:i + 4])
    for w in EN_WORD_RE.findall(text):
        grams.add(w.lower())
    return grams


def build_clusters(entries):
    """按 #标签 与反复出现的短语聚类。"""
    tag_clusters = defaultdict(list)
    phrase_clusters = defaultdict(list)
    for e in entries:
        for t in e["tags"]:
            tag_clusters[t].append(e)
        for g in _grams(e["text"]):
            phrase_clusters[g].append(e)
    return tag_clusters, phrase_clusters


def _dedupe_phrases(phrase_clusters):
    """去掉被更长短语覆盖且证据集相同/更小的短短语，避免同义重复。"""
    items = []
    for g, es in phrase_clusters.items():
        dates = {e["date"] for e in es}
        items.append((g, len(dates), frozenset(id(x) for x in es)))
    kept = []
    for g, n, sig in sorted(items, key=lambda x: (-x[1], -len(x[0]))):
        if any(n <= n2 and sig <= sig2 for _g2, n2, sig2 in kept):
            continue
        kept.append((g, n, sig))
    return {g: sig for g, _n, sig in kept}


def distill(entries, min_evidence=3, max_rules=10):
    tag_clusters, phrase_clusters = build_clusters(entries)
    keep_sigs = _dedupe_phrases(phrase_clusters)

    candidates = []
    for key, es in tag_clusters.items():
        candidates.append({"kind": "tag", "key": f"#{key}", "entries": es})
    for g, sig in keep_sigs.items():
        es = [e for e in phrase_clusters[g] if id(e) in sig]
        candidates.append({"kind": "phrase", "key": g, "entries": es})

    rules, insufficient = [], []
    seen_sig = set()
    for c in candidates:
        es = c["entries"]
        dates = sorted({e["date"] for e in es if e["date"]})
        sig = frozenset(id(x) for x in es)
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        evidence = [{"date": e["date"], "file": e["file"], "line": e["line"],
                     "snippet": e["text"][:SNIPPET_LEN]} for e in es[:6]]
        item = {
            "rule": f"围绕「{c['key']}」的重复模式",
            "kind": c["kind"],
            "key": c["key"],
            "occurrences": len(es),
            "distinct_dates": len(dates),
            "evidence": evidence,
        }
        if len(dates) >= min_evidence:
            # 置信度为启发式（不是实测准确率）：3 个日期 0.50，每多 1 个日期 +0.08，上限 0.90
            item["confidence"] = round(min(0.90, 0.50 + 0.08 * (len(dates) - 3)), 2)
            item["confidence_note"] = "启发式估计，非实测准确率；需用户确认后再写入长期备忘"
            rules.append(item)
        else:
            item["insufficient_reason"] = f"仅有 {len(dates)} 个不同日期的证据（需 ≥{min_evidence}）"
            insufficient.append(item)

    rules.sort(key=lambda x: (-x["distinct_dates"], -x["occurrences"]))
    insufficient.sort(key=lambda x: (-x["distinct_dates"], -x["occurrences"]))
    return rules[:max_rules], insufficient[:max_rules]


def print_report(rules, insufficient, total_entries):
    print("=" * 62)
    print("【经验蒸馏报告】")
    print("=" * 62)
    print(f"\n已扫描记忆条目：{total_entries} 条")
    print(f"候选规律（证据充分）：{len(rules)} 条   证据不足（仅候选）：{len(insufficient)} 条\n")

    if rules:
        print("📋 候选规律（未写入，待确认）：")
        for i, r in enumerate(rules, 1):
            print(f"\n  {i}. {r['rule']}")
            print(f"     出现 {r['occurrences']} 次 / 覆盖 {r['distinct_dates']} 个日期"
                  f" / 置信度 {r['confidence']}（启发式）")
            for ev in r["evidence"][:3]:
                print(f"     证据 {ev['date']} {ev['file']}:{ev['line']} — {ev['snippet']}")
    else:
        print("📋 暂无证据充分的规律（同类事件需在 ≥3 个不同日期出现）")

    if insufficient:
        print("\n🕓 证据不足，暂不构成规则：")
        for r in insufficient[:5]:
            print(f"  · {r['key']}（{r['insufficient_reason']}）")


def build_output(rules, insufficient, memory_dir, total_entries, min_evidence):
    return {
        "metadata": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "memory_dir": memory_dir,
            "entries_scanned": total_entries,
            "min_evidence": min_evidence,
            "note": "本文件仅为候选规律，未经用户确认不得写入长期备忘",
        },
        "rules": rules,
        "insufficient": insufficient,
    }


# ---------------- 演示与自测 ----------------

DEMO_ENTRIES = [
    ("2026-09-01", "交付报表一律输出 xlsx 格式，用户不接受 csv ｜ #报表"),
    ("2026-09-08", "报表交付前先跑一次行数守恒核对 ｜ #报表"),
    ("2026-09-15", "报表默认加审计日志，方便回溯 ｜ #报表"),
    ("2026-09-22", "报表文件名统一带日期后缀 ｜ #报表"),
    ("2026-09-05", "会议纪要要按人分组 ｜ #纪要"),
    ("2026-09-12", "会议纪要结尾必须带待办清单 ｜ #纪要"),
]


def _write_demo_dir(tmp):
    os.makedirs(tmp, exist_ok=True)
    by_date = defaultdict(list)
    for d, text in DEMO_ENTRIES:
        by_date[d].append(text)
    for d, texts in by_date.items():
        with open(os.path.join(tmp, f"{d}.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {d} 工作日志\n\n")
            for t in texts:
                fh.write(f"- [{d}] {t}\n")
    return tmp


def run_demo():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        _write_demo_dir(os.path.join(tmp, "memory"))
        entries = load_entries(os.path.join(tmp, "memory"))
        rules, insuff = distill(entries)
        print_report(rules, insuff, len(entries))


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        mem = _write_demo_dir(os.path.join(tmp, "memory"))
        entries = load_entries(mem)
        rules, insuff = distill(entries, min_evidence=3)

        tag_rules = [r for r in rules if r["key"] == "#报表"]
        assert tag_rules, "应有 #报表 的候选规律"
        assert tag_rules[0]["distinct_dates"] == 4, f"#报表 应有 4 个日期，实际 {tag_rules[0]['distinct_dates']}"
        assert len(tag_rules[0]["evidence"]) >= 3, "证据链至少 3 条"
        # 证据日期必须真实存在于目录
        files = set(os.listdir(mem))
        for ev in tag_rules[0]["evidence"]:
            assert f"{ev['date']}.md" in files, f"证据日期 {ev['date']} 在目录中不存在"

        assert any(r["key"] == "#纪要" for r in insuff), "#纪要 只有 2 个日期，应归入证据不足"
        assert not any(r["key"] == "#纪要" for r in rules), "证据不足的不能被写成规则"

        out = build_output(rules, insuff, mem, len(entries), 3)
        assert out["metadata"]["min_evidence"] == 3

    print("✅ 自测通过：")
    print("   · #报表（4 个日期）生成候选规律，证据链 ≥3 条且日期真实存在")
    print("   · #纪要（2 个日期）被正确拦下，进入「证据不足」而非规则")
    return 0


def main():
    ap = argparse.ArgumentParser(description="经验蒸馏引擎（带证据链硬约束）")
    ap.add_argument("--memory-dir", help="记忆目录")
    ap.add_argument("--days", type=int, help="仅分析最近 N 天（以目录内最新日期为基准）")
    ap.add_argument("--min-evidence", type=int, default=3, help="成为规则所需的最少不同日期数（默认 3）")
    ap.add_argument("--output", help="输出候选规律 JSON 路径")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出到标准输出")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if args.demo:
        run_demo()
        return 0

    if not args.memory_dir:
        print("用法：experience_distiller.py --memory-dir <目录> [--days 30] [--min-evidence 3] [--output rules.json]")
        return 2
    if not os.path.isdir(args.memory_dir):
        print(f"❌ 记忆目录不存在：{args.memory_dir}")
        return 2

    entries = load_entries(args.memory_dir, args.days)
    if not entries:
        print(f"❌ 目录中没有可分析的记忆条目：{args.memory_dir}")
        return 2

    rules, insuff = distill(entries, args.min_evidence)
    payload = build_output(rules, insuff, args.memory_dir, len(entries), args.min_evidence)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_report(rules, insuff, len(entries))

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        print(f"\n📄 候选规律已保存：{args.output}")
        print("   提示：写入长期备忘前先跑 check_memory.py --rules 校验证据链")
    return 0


if __name__ == "__main__":
    sys.exit(main())
