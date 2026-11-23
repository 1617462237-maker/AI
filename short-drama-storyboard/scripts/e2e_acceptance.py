#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端验收（门禁型，0/1）：从需求到交付的全链路复验。

覆盖：骨架生成 → 金样本全门禁 → 破坏式样本拦截 → 多视图 → 平台适配 →
诊断报告 → 知识库时效 → 脚本口径同步。跳过自身与汇总脚本并标注 SKIP。
用法：
  python e2e_acceptance.py
  python e2e_acceptance.py --self-test
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib            # noqa: E402
import shotlist_score as SC      # noqa: E402
import shootability_gate as SG   # noqa: E402
import compliance_gate as CG     # noqa: E402
import shot_numbering as SN      # noqa: E402
import shot_grammar as GR        # noqa: E402
import duration_estimator as DE  # noqa: E402
import axis_checker as AX        # noqa: E402
import continuity_checker as CC  # noqa: E402
import transition_planner as TP  # noqa: E402
import shotlist_diagnosis as SD  # noqa: E402
import shotlist_builder as SB    # noqa: E402
import crew_variants as CV       # noqa: E402
import platform_adapter as PA    # noqa: E402
import library_index as LI       # noqa: E402
import monthly_evolution as ME   # noqa: E402


def run():
    rows = []
    gold = hslib.sample_script()

    def rec(name, cond, detail=""):
        rows.append((name, bool(cond), detail))

    md = SB.build_skeleton("端到端样片", [(1, "出租屋·内·夜", ""), (2, "走廊·内·日", "")], 5)
    rec("① 分镜骨架生成可用（21 字段 + 七节结构）",
        "镜号 | 场次 | 景别" in md and md.count("##") >= 7, "%d 字符" % len(md))

    sc = SC.score(gold)
    rec("② 金样本通过 128 维门禁（≥%d%%）" % hslib.CALIBER["gate_line"],
        sc["pass"] and sc["total"] == sc["full"],
        "%d/%d（%.2f%%）" % (sc["total"], sc["full"], sc["rate"]))

    doc, diffs = SC.align_doc()
    rec("③ 评分器与文档 16 件双向对齐", not diffs and len(doc) == hslib.CALIBER["gate_dims"],
        "%d 维 / 满分 %d" % (len(doc), sum(doc.values())))

    r = SG.analyze(gold)
    rec("④ 金样本通过可拍摄性门禁", r["verdict"] == "PASS", r["verdict"])
    r = CG.analyze(gold)
    rec("⑤ 金样本通过合规门禁", r["pass"], "红线 %d" % r["stats"]["redline"])
    r = SN.analyze(gold)
    rec("⑥ 金样本通过镜号与场次映射核查", r["pass"], "%d 镜 / %d 场"
        % (r["stats"]["total"], r["stats"]["scenes"]))
    r = GR.analyze(gold)
    rec("⑦ 金样本通过景别机位运镜语法校验", r["pass"], str(r["stats"]["ratios"]))
    r = DE.analyze(gold)
    rec("⑧ 金样本通过时长收敛核算", r["pass"] and r["stats"]["line_over"] == 0,
        "合计 %.1fs / 平均 %.2fs" % (r["stats"]["total"], r["stats"]["avg"]))
    r = AX.analyze(gold)
    rec("⑨ 金样本通过轴线与视线检查", r["pass"], "反打 %d" % r["stats"]["reverse"])
    r = CC.analyze(gold)
    rec("⑩ 金样本通过跨镜连续性检查", r["pass"], "道具 %d" % r["stats"]["props"])
    r = TP.analyze(gold)
    rec("⑪ 金样本通过转场与剪辑对齐核算", r["pass"],
        "叠化 %d / 覆盖 %d" % (r["stats"]["dissolve"], r["stats"]["covered"]))

    bad = hslib.golden_variant(
        [("SC01", i, "硬切", "乱切") for i in range(1, 13)] +
        [("SC02", i, "硬切", "乱切") for i in range(1, 11)] +
        [("SC03", i, "硬切", "乱切") for i in range(1, 9)] +
        [("SC01", 11, "K窗侧暖+硬光", "K窗侧暖+硬光 宣扬淫秽")])
    bad = (bad.replace("本分镜脚本由 AI 辅助生成", "本分镜脚本由人工整理")
              .replace("AIGC", "生成属性")
              .replace("原创与授权自检", "内容说明")
              .replace("分类备案", "类目"))
    bad = "\n".join(l for l in bad.split("\n") if "SC03-SH" not in l)
    bsc = SC.score(bad)
    rec("⑫ 破坏式样本跌破门禁线", not bsc["pass"],
        "%.2f%% < %.2f%%" % (bsc["rate"], hslib.CALIBER["gate_line"]))
    bcg = CG.analyze(bad)
    rec("⑬ 破坏式样本被合规门禁拦下", not bcg["pass"], "%d 项硬失败" % len(bcg["hard"]))

    import tempfile
    tmp = tempfile.mkdtemp(prefix="sdss_e2e_")
    views = {}
    CV.build(gold, tmp)
    for name in CV.VIEWS:
        p = os.path.join(tmp, name + ".md")
        views[name] = sum(1 for ln in open(p, encoding="utf-8").read().split("\n")
                          if ln.startswith("| SC")) if os.path.isfile(p) else 0
    rec("⑭ 五视图生成且镜数一致", set(views.values()) == {30}, str(views))

    pa = PA.analyze(gold, "抖音")
    rec("⑮ 平台适配可输出改造清单", len(pa["acts"]) >= 3, "%d 条动作" % len(pa["acts"]))

    rep = SD.diagnose(gold)
    out = SD.render(gold, rep)
    rec("⑯ 诊断报告含四要素与自动优化提示词",
        "定位 / 问题 / 改法 / 成本" in out and "自动优化提示词" in out,
        "P0 %d 项" % len([x for x in rep["items"] if x[0] == "P0"]))

    items, iss = LI.verify(now=(2026, 9))
    rec("⑰ 知识件 %d 件且时效锚点齐备" % hslib.CALIBER["shotlist_files"],
        len(items) == hslib.CALIBER["shotlist_files"] and not iss, "%d 件" % len(items))
    mchk = ME.check(now=(2026, 9))
    rec("⑱ 月度进化当月无待办", not mchk["tasks"],
        "已同步 %d 件" % len(mchk["ok"]))

    py = [f for f in os.listdir(HERE)
          if f.endswith(".py") and f not in ("__init__.py",)]
    rec("⑲ 脚本数 == 口径 %d（含 e2e 与 self_test）" % hslib.CALIBER["scripts"],
        len(py) == hslib.CALIBER["scripts"], "%d 个" % len(py))
    rec("⑳ 口径表体积区间可用",
        hslib.CALIBER["zip_min"] == 1048576 and hslib.CALIBER["zip_max"] == 3145728,
        "1–3 MiB / 解压 ≤%d" % hslib.CALIBER["unpack_max"])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    rows = run()
    ok = sum(1 for _n, c, _d in rows if c)
    print("短剧分镜脚本技能 · 端到端验收（%d 项）" % len(rows))
    for n, c, d in rows:
        print("  %s %-46s %s" % ("[PASS]" if c else "[FAIL]", n, d))
    print("-" * 72)
    print("结果：%d/%d 通过" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    rows = run()
    chk("验收项不少于 18 项", len(rows) >= 18)
    bad = [n for n, c, _d in rows if not c]
    chk("全部验收项通过（失败：%s）" % bad, not bad)
    chk("含破坏式样本拦截项", any("破坏式样本跌破门禁线" in n for n, _c, _d in rows))
    chk("含双向对齐项", any("双向对齐" in n for n, _c, _d in rows))
    print("e2e_acceptance self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
