#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 模型适配规划（报告型，返回 0）：分镜 → 出图/出视频提示词接口与成本预估。

模型参数按月变化，本脚本结论以「当期核验」口径输出，须复核各平台官方档位。
用法：
  python ai_adaptation_planner.py --input 分镜脚本.md [--model 可灵] [--out 提示词.txt]
  python ai_adaptation_planner.py --list
  python ai_adaptation_planner.py --self-test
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

MODELS = {
    "即梦": {"shot": (3.0, 30.0), "strength": "参考图锁角色一致性最强；自带原生音频",
             "waste": 0.30, "note": "长镜可一次覆盖多镜，废片率约三成"},
    "可灵": {"shot": (3.0, 15.0), "strength": "复杂肢体动作精准；单帧画质高；首尾帧控制",
             "waste": 0.40, "note": "跨镜一致性靠首尾帧手动控制；普通对白需后期对轨"},
    "万镜一刻": {"shot": (5.0, 10.0), "strength": "全链路工作流，五模块协同",
                "waste": 0.35, "note": "网文改编批量"},
    "Veo": {"shot": (3.0, 10.0), "strength": "照片级真实感，原生音频",
            "waste": 0.35, "note": "写实类"},
    "Runway": {"shot": (3.0, 10.0), "strength": "多镜头叙事，角色/场景一致性强",
               "waste": 0.35, "note": "电影感创作"},
}
ANCHOR_LOCK = "角色形象与参考图完全一致；same wardrobe as previous shot, no changes"


def _n(s, k):
    return (s.get(k, "") or "").strip()


def to_prompt(s, model="可灵"):
    """把单镜转写出图/出视频提示词（六要素）。"""
    seg = ["景别：" + (_n(s, "size") or "中景"),
           "主体：" + (_n(s, "visual") or "—"),
           "动作：" + (_n(s, "action") or "—"),
           "环境：" + (_n(s, "scene") or "—"),
           "光位：" + (_n(s, "light") or "—"),
           "色调：" + (_n(s, "color") or "—"),
           "画幅：9:16 竖屏"]
    if _n(s, "line") and _n(s, "line") not in ("—", "-", "无"):
        seg.append("说话镜：" + _n(s, "line"))
    seg.append("锁定：" + ANCHOR_LOCK)
    dur = s.get("dur_v") or 0
    lo, hi = MODELS[model]["shot"]
    if dur < lo or dur > hi:
        seg.append("时长提示：本镜 %.1fs，超出 %s 单次区间 %.0f–%.0fs，需拆镜或续写"
                   % (dur, model, lo, hi))
    return "｜".join(seg)


def analyze(text, model="可灵"):
    shots = hslib.parse_shotlist(text)
    if not shots:
        return {"pass": False, "issues": ["未解析到分镜数据行"], "stats": {}, "plan": []}
    spec = MODELS[model]
    lo, hi = spec["shot"]
    over = [s["no"] for s in shots if (s.get("dur_v") or 0) > hi]
    under = [s["no"] for s in shots if (s.get("dur_v") or 0) < lo]
    multi_move = []
    for s in shots:
        mv = _n(s, "move")
        if len([m for m in ("推", "拉", "摇", "移", "跟", "升", "降", "环绕", "甩", "变焦")
                if m in mv]) > 1:
            multi_move.append(s["no"])
    plan = []
    if over:
        plan.append("超单次时长镜 %d 个（%s），需拆镜或分段续写" % (len(over), over[:3]))
    if under:
        plan.append("短于单次下限镜 %d 个（%s），可合并生成后裁切" % (len(under), under[:3]))
    if multi_move:
        plan.append("单镜内多次运动镜 %d 个（%s），建议降到 1 次以免崩坏"
                    % (len(multi_move), multi_move[:3]))
    total = sum(s.get("dur_v") or 0 for s in shots)
    est = total * (1 + spec["waste"])
    plan.append("有效时长 %.1fs ｜ 含 %.0f%% 废片率后预计生成 %.1fs"
                % (total, spec["waste"] * 100, est))
    return {"pass": True, "issues": [], "plan": plan,
            "stats": {"model": model, "shots": len(shots), "over": len(over),
                      "under": len(under), "multi": len(multi_move),
                      "total": round(total, 1), "est": round(est, 1),
                      "strength": spec["strength"]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--model", default="可灵")
    ap.add_argument("--out")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.list:
        for k, v in MODELS.items():
            print("  %-8s 单次 %.0f–%.0fs ｜ 废片率 %.0f%% ｜ %s"
                  % (k, v["shot"][0], v["shot"][1], v["waste"] * 100, v["strength"]))
        return 0
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    if a.model not in MODELS:
        print("[FAIL] 未知模型 %s，可选：%s" % (a.model, "、".join(MODELS)))
        return 1
    r = analyze(text, a.model)
    print("AI 模型适配规划（%s）" % a.model)
    print("  镜头 %d ｜ 超长 %d ｜ 过短 %d ｜ 多运动 %d ｜ 预计生成 %.1fs"
          % (r["stats"]["shots"], r["stats"]["over"], r["stats"]["under"],
             r["stats"]["multi"], r["stats"]["est"]))
    for p in r["plan"]:
        print("  [PLAN ] " + p)
    if a.out:
        shots = hslib.parse_shotlist(text)
        L = ["# AI 生成提示词清单（%s）" % a.model, "",
             "> 每镜复制下方提示词；角色锚定描述逐镜重复（模型无跨镜记忆）。",
             "> 内容属性：本分镜脚本由 AI 辅助生成，内容为虚构创作，仅供拍摄参考。", ""]
        for s in shots:
            L.append("## " + s["no"])
            L.append("")
            L.append(to_prompt(s, a.model))
            L.append("")
        p = os.path.abspath(a.out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8", newline="\n").write("\n".join(L))
        print("  提示词清单已输出：%s" % p)
    return 0


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    gold = hslib.sample_script()
    r = analyze(gold, "可灵")
    chk("可灵适配可运行", r["stats"]["shots"] == 30)
    chk("模型字典 5 个", len(MODELS) == 5)
    p = to_prompt(hslib.sample_shotlist()[0], "可灵")
    chk("提示词含六要素", all(k in p for k in ("景别", "主体", "动作", "环境", "光位", "色调")))
    chk("提示词含角色锁定", "参考图完全一致" in p)
    r2 = analyze(gold, "即梦")
    chk("即梦档位更宽（超长镜更少）", r2["stats"]["over"] <= r["stats"]["over"])
    chk("空输入 FAIL", not analyze("x", "可灵")["pass"])
    print("ai_adaptation_planner self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
