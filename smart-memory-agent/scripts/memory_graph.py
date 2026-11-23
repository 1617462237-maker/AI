#!/usr/bin/env python3
"""记忆关联图谱生成器（memory_graph.py）

扫描真实记忆目录，生成条目—标签—时间的关联图谱，输出 Mermaid（可嵌入 Markdown）
或 DOT（Graphviz）格式。用于体检时直观查看记忆网络与薄弱区域。

用法：
  python3 memory_graph.py --memory-dir <目录> --output graph.mmd
  python3 memory_graph.py --memory-dir <目录> --output graph.dot --format dot
  python3 memory_graph.py --memory-dir <目录> --days 30 --summary-only
  python3 memory_graph.py --demo | --selftest

退出码：0 = 正常；2 = 输入问题
"""

import argparse
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
ENTRY_RE = re.compile(r"^\s*[-*]\s+(.*)$")
ENTRY_DATE_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2})\]")
TAG_RE = re.compile(r"#([\w\u4e00-\u9fa5-]+)")
MAX_TIME_CHAIN = 60  # 超过该条目数则不画时间链，避免图谱不可读


def load_entries(memory_dir, days=None):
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
                    "file": name, "line": i,
                    "date": dm.group(1) if dm else file_date,
                    "text": text, "tags": TAG_RE.findall(text),
                })
    if days and entries:
        dates = sorted({e["date"] for e in entries if e["date"]})
        if dates:
            latest = dates[-1]
            keep = {}
            for d in dates:
                try:
                    diff = abs((datetime.strptime(latest, "%Y-%m-%d") - datetime.strptime(d, "%Y-%m-%d")).days)
                except ValueError:
                    diff = 0
                if diff <= days:
                    keep[d] = True
            entries = [e for e in entries if e["date"] in keep]
    return entries


def _node_id(entry):
    stem = entry["file"].rsplit(".", 1)[0]
    return re.sub(r"[^0-9A-Za-z_]", "_", f"{stem}_{entry['line']}")


def build_graph(entries):
    """构建 nodes / edges。时间链必须按 (日期, 文件, 行号) 排序后两两相连。"""
    nodes, edges = {}, []

    tag_of = defaultdict(list)
    for e in entries:
        nid = _node_id(e)
        nodes[nid] = {
            "label": f"{e['date'] or '无日期'}·{e['line']}\n{e['text'][:14]}",
            "type": "entry",
            "attrs": {"date": e["date"], "tags": e["tags"], "file": e["file"]},
        }
        for t in e["tags"]:
            tid = f"tag_{re.sub(r'[^0-9A-Za-z_]', '_', t)}"
            if tid not in nodes:
                nodes[tid] = {"label": f"#{t}", "type": "tag", "attrs": {}}
            edges.append((nid, tid, "标签", 1.0))
            tag_of[t].append(nid)

    # 时间链：显式按排序后的相邻对连接（修复旧版把 id 串成自环的缺陷）
    ordered = sorted(entries, key=lambda e: (e["date"] or "0000-00-00", e["file"], e["line"]))
    if len(ordered) <= MAX_TIME_CHAIN:
        for a, b in zip(ordered, ordered[1:]):
            edges.append((_node_id(a), _node_id(b), "时间序列", 0.3))

    # 同标签条目之间的共享关联
    for t, ids in tag_of.items():
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                edges.append((ids[i], ids[j], f"共享#{t}", 0.6))

    return nodes, edges


def graph_stats(nodes, entries):
    tags = Counter(t for e in entries for t in e["tags"])
    return {
        "total_nodes": len(nodes),
        "total_entries": len(entries),
        "total_edges": None,  # 由调用方填充
        "tag_distribution": dict(tags.most_common(8)),
        "untagged": sum(1 for e in entries if not e["tags"]),
        "date_span": (
            (min(e["date"] for e in entries if e["date"]), max(e["date"] for e in entries if e["date"]))
            if any(e["date"] for e in entries) else (None, None)
        ),
    }


def to_mermaid(nodes, edges):
    lines = ["graph TD",
             "    classDef entry fill:#e1f5fe,stroke:#0288d1,stroke-width:1.5px",
             "    classDef tag fill:#f3e5f5,stroke:#7b1fa2,stroke-width:1px"]
    for nid, n in nodes.items():
        if n["type"] == "entry":
            label = n["label"].replace("\n", "<br/>")
            lines.append(f'    {nid}["{label}"]:::entry')
        else:
            lines.append(f'    {nid}(["{n["label"]}"]):::tag')
    for s, t, label, w in edges:
        if s == t:
            continue  # 自环无意义，直接丢弃（防御性）
        if w >= 1.0:
            lines.append(f"    {s} -->|{label}| {t}")
        else:
            lines.append(f"    {s} -.->|{label}| {t}")
    return "\n".join(lines)


def to_dot(nodes, edges):
    lines = ["digraph memory_graph {", "    rankdir=TB;",
             "    node [fontname='Arial', fontsize=10];",
             "    edge [fontname='Arial', fontsize=8];"]
    for nid, n in nodes.items():
        label = n["label"].replace("\n", "\\n")
        if n["type"] == "entry":
            lines.append(f'    {nid} [label="{label}", shape=box, style="filled", fillcolor="#e1f5fe", color="#0288d1"];')
        else:
            lines.append(f'    {nid} [label="{label}", shape=ellipse, style="filled", fillcolor="#f3e5f5", color="#7b1fa2"];')
    for s, t, label, w in edges:
        if s == t:
            continue
        style = "" if w >= 1.0 else ", style=dashed, color=gray"
        lines.append(f'    {s} -> {t} [label="{label}"{style}];')
    lines.append("}")
    return "\n".join(lines)


def print_summary(nodes, edges, stats):
    print("=" * 62)
    print("【记忆关联图谱分析】")
    print("=" * 62)
    print(f"\n条目数：{stats['total_entries']}   节点数：{stats['total_nodes']}   边数：{len(edges)}")
    if stats["date_span"][0]:
        print(f"时间跨度：{stats['date_span'][0]} → {stats['date_span'][1]}")
    print(f"无标签条目：{stats['untagged']}")
    if stats["tag_distribution"]:
        print("\n标签分布：")
        for t, c in stats["tag_distribution"].items():
            print(f"  #{t}: {c}")
    print("\n洞察：")
    if stats["total_entries"] and stats["untagged"] / stats["total_entries"] > 0.5:
        print("  → 过半条目没有标签，按主题检索会失效；建议补 #标签")
    if stats["tag_distribution"] and max(stats["tag_distribution"].values()) >= 3:
        top = max(stats["tag_distribution"], key=stats["tag_distribution"].get)
        print(f"  → 最集中的主题是 #{top}（{stats['tag_distribution'][top]} 条），是复盘蒸馏的首选对象")
    if len(edges) == 0 and stats["total_entries"]:
        print("  → 条目之间没有关联，记忆是孤立点，建议统一标签体系")


# ---------------- 演示与自测 ----------------

DEMO = [
    ("2026-09-01", "用户偏好报表输出 xlsx ｜ #报表"),
    ("2026-09-08", "报表交付前行数守恒核对 ｜ #报表"),
    ("2026-09-15", "会议纪要按人分组 ｜ #纪要"),
]


def _write_demo_dir(tmp):
    os.makedirs(tmp, exist_ok=True)
    by_date = defaultdict(list)
    for d, text in DEMO:
        by_date[d].append(text)
    for d, texts in by_date.items():
        with open(os.path.join(tmp, f"{d}.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {d}\n\n")
            for t in texts:
                fh.write(f"- [{d}] {t}\n")
    return tmp


def run_demo():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        mem = _write_demo_dir(os.path.join(tmp, "memory"))
        entries = load_entries(mem)
        nodes, edges = build_graph(entries)
        print_summary(nodes, edges, graph_stats(nodes, entries))
        print("\nMermaid 预览：")
        for line in to_mermaid(nodes, edges).splitlines()[:12]:
            print("  " + line)
        print("  ...")


def selftest():
    """回归测试：确保时间链不是自环（旧版缺陷），且共享标签边正确。"""
    entries = [
        {"file": "2026-09-01.md", "line": 3, "date": "2026-09-01", "text": "甲 #报表", "tags": ["报表"]},
        {"file": "2026-09-02.md", "line": 3, "date": "2026-09-02", "text": "乙 #报表", "tags": ["报表"]},
        {"file": "2026-09-03.md", "line": 3, "date": "2026-09-03", "text": "丙 #纪要", "tags": ["纪要"]},
    ]
    nodes, edges = build_graph(entries)

    self_loops = [e for e in edges if e[0] == e[1]]
    assert not self_loops, f"图不应含自环，实际：{self_loops}"

    chain = [(s, t) for s, t, lb, _w in edges if lb == "时间序列"]
    assert len(chain) == 2, f"3 个条目应产生 2 条时间链边，实际 {chain}"
    expected_first = (_node_id(entries[0]), _node_id(entries[1]))
    assert chain[0] == expected_first, f"时间链首边应为 09-01→09-02，实际 {chain[0]}"

    shared = [(s, t) for s, t, lb, _w in edges if lb == "共享#报表"]
    assert len(shared) == 1, f"两条 #报表 应产生 1 条共享边，实际 {shared}"

    mermaid = to_mermaid(nodes, edges)
    assert mermaid.count("时间序列") == 2, "Mermaid 输出应含 2 条时间链边"
    assert "时间序列" in mermaid and "-.->" in mermaid, "弱关联应使用虚线"

    print("✅ 自测通过（含旧版缺陷回归）：")
    print("   · 无自环；时间链首边为 09-01 → 09-02（旧版此处塌成自环，已修复）")
    print("   · 共享标签边正确生成；Mermaid 虚线样式生效")
    return 0


def main():
    ap = argparse.ArgumentParser(description="记忆关联图谱生成器")
    ap.add_argument("--memory-dir", help="记忆目录")
    ap.add_argument("--output", help="输出文件路径")
    ap.add_argument("--format", choices=["mermaid", "dot"], default="mermaid")
    ap.add_argument("--days", type=int, help="仅分析最近 N 天")
    ap.add_argument("--summary-only", action="store_true", help="只打印统计，不输出图谱文件")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if args.demo:
        run_demo()
        return 0

    if not args.memory_dir:
        print("用法：memory_graph.py --memory-dir <目录> [--output graph.mmd] [--format mermaid|dot]")
        return 2
    if not os.path.isdir(args.memory_dir):
        print(f"❌ 记忆目录不存在：{args.memory_dir}")
        return 2

    entries = load_entries(args.memory_dir, args.days)
    if not entries:
        print(f"❌ 目录中没有可分析的记忆条目：{args.memory_dir}")
        return 2

    nodes, edges = build_graph(entries)
    print_summary(nodes, edges, graph_stats(nodes, entries))

    if args.output and not args.summary_only:
        content = to_mermaid(nodes, edges) if args.format == "mermaid" else to_dot(nodes, edges)
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(content)
        print(f"\n📄 图谱已保存：{args.output}（{args.format}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
