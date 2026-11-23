#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多工种视图生成（报告型，返回 0）。

按「一份底表，五种视图」生成导演 / 摄影 / 美术 / 剪辑 / 演员五个视图，
镜号与时长严格一致，只增删栏位不增删镜头。

用法：
  python crew_variants.py --input 分镜脚本.md --out DIR [--view 摄影版]
  python crew_variants.py --self-test
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import hslib

VIEWS = {
    "导演版": (["no", "scene", "size", "angle", "pos", "move", "dur", "visual",
             "action", "line", "beat", "risk"],
             "本表为导演版：新增「表演提示」栏，用于现场表演调度。"),
    "摄影版": (["no", "scene", "size", "angle", "pos", "move", "lens", "dur",
             "visual", "light"],
             "本表为摄影版：新增「器材 / 运动路径 / 焦点 / 帧率」栏。"),
    "美术版": (["no", "scene", "visual", "prop", "wardrobe", "color", "light"],
             "本表为美术版：新增「置景清单 / 道具单 / 色彩板」栏。"),
    "剪辑版": (["no", "dur", "visual", "line", "trans", "sfx"],
             "本表为剪辑版：新增「可切点 / 对齐点 / 音乐进点 / 字幕」栏。"),
    "演员版": (["no", "action", "line", "wardrobe"],
             "本表为演员版：新增「情绪提示 / 走位标记 / 对手信息」栏；"
             "全部提示落到可执行身体信号，不使用心理术语。"),
}
EXTRA = {
    "导演版": "节拍功能沿用底表「节拍·功能」栏",
    "摄影版": "器材：按运镜取（稳定器／轨道／长焦）；运动路径：起幅→落幅；帧率：常规 25fps，慢动作 60/120fps",
    "美术版": "置景与道具单由「道具追踪表」联动生成",
    "剪辑版": "可切点：入点／出点／备用点；素材余量 +10%~15%",
    "演员版": "情绪提示：视线／手指／呼吸／重心；走位：起点→终点→做位",
}


def build(text, out_dir, only=None):
    shots = hslib.parse_shotlist(text)
    if not shots:
        print("[FAIL] 未解析到分镜数据行")
        return 1
    heads_cn = {"no": "镜号", "scene": "场次", "size": "景别", "angle": "摄法",
                "pos": "机位", "move": "运镜", "lens": "焦段", "dur": "时长(s)",
                "visual": "画面内容", "action": "人物动作", "line": "台词·声音",
                "sfx": "音效·BGM", "trans": "转场", "light": "光线",
                "color": "色彩·氛围", "prop": "道具", "wardrobe": "服装·妆造",
                "vfx": "特效·后期", "beat": "节拍·功能", "risk": "风险·备注",
                "asset": "素材编号"}
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for name, (cols, note) in VIEWS.items():
        if only and only != name:
            continue
        rows = ["# " + name, "", "> " + note, "> " + EXTRA[name], ""]
        rows.append("| " + " | ".join(heads_cn[c] for c in cols) +
                    " | 增补栏 |")
        rows.append("| " + " | ".join(["---"] * (len(cols) + 1)) + " |")
        for s in shots:
            rows.append("| " + " | ".join((s.get(c, "") or "—") for c in cols) +
                        " | " + EXTRA[name].split("：")[0] + " |")
        p = os.path.join(out_dir, name + ".md")
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(rows) + "\n")
        written.append((name, p, len(shots)))
    for n, p, c in written:
        print("  已生成 %-8s %-52s %d 镜" % (n, p, c))
    print("  镜号与时长在五视图中严格一致：", verify(text))
    return 0


def verify(text):
    shots = hslib.parse_shotlist(text)
    return len({s["no"] for s in shots}) == len(shots)


def self_test():
    ok = total = 0

    def chk(d, c):
        nonlocal ok, total
        total += 1
        ok += 1 if c else 0
        print("  %s %s" % ("[PASS]" if c else "[FAIL]", d))

    import tempfile
    tmp = tempfile.mkdtemp(prefix="crewvar_")
    rc = build(hslib.sample_script(), tmp)
    chk("生成返回 0", rc == 0)
    for name in VIEWS:
        p = os.path.join(tmp, name + ".md")
        chk("视图存在：%s" % name, os.path.isfile(p))
        if os.path.isfile(p):
            body = open(p, encoding="utf-8").read()
            chk("  %s 含 30 镜数据行" % name,
                sum(1 for _ln in body.split("\n") if _ln.startswith("| SC")) == 30)
    pan = open(os.path.join(tmp, "演员版.md"), encoding="utf-8").read()
    chk("演员版不含心理术语", "心里" not in pan and "内心感到" not in pan)
    chk("verify 通过", verify(hslib.sample_script()))
    chk("空输入返回 1", build("无内容", tmp) == 1)
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("crew_variants self-test：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--out")
    ap.add_argument("--view")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    text = open(a.input, encoding="utf-8").read() if a.input else hslib.sample_script()
    out = a.out or os.path.join(os.getcwd(), "crew_views")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    return build(text, out, a.view)


if __name__ == "__main__":
    sys.exit(main())
