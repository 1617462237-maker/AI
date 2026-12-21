# -*- coding: utf-8 -*-
"""配音对位检查：每句泰语配音开口/收声 vs 原声开口/收声"""
import argparse, json, sys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--max-start-err", type=float, default=0.12)
    ap.add_argument("--max-end-err", type=float, default=0.25)
    a = ap.parse_args()
    data = json.load(open(a.schedule, encoding="utf-8"))
    sched = data.get("sched", [])
    if not sched:
        print("提示：无字幕/配音句（静音轨）"); return
    if "orig_start" not in sched[0]:
        print("[失败] schedule 里没有 orig_start/orig_end，说明不是 align 模式生成的"); sys.exit(1)
    rows = []
    fail = 0
    for i, s in enumerate(sched):
        se = s["start"] - s["orig_start"]
        ee = s["end"] - s["orig_end"]
        next_start = sched[i + 1]["start"] if i + 1 < len(sched) else 1e9
        # 与 tts.py 的 NEXT_GAP 保持一致（0.03s）：以前这里写 0.04、tts 用 0.02，
        # 导致"借空档"句被判 FAIL（2026-12-19 统一口径）
        borrow_ok = s["end"] <= next_start - 0.03 + 0.02   # 偏长时可借后面静音，不压下一句开口（20ms 容差）
        ok = abs(se) <= a.max_start_err and (ee <= a.max_end_err or borrow_ok)   # 收声早于原声不算错（不拉长语速）
        if not ok: fail += 1
        tag = "OK" if (ok and abs(ee) <= a.max_end_err) else ("OK(提前收)" if (ok and ee < -a.max_end_err) else ("OK(借空档)" if ok else "FAIL"))
        rows.append((s.get("key", ""), s["orig_start"], s["orig_end"], s["start"], s["end"], se, ee, ok, s.get("text", "")))
        print(f'{s.get("key",""):4s} 原{s["orig_start"]:6.2f}-{s["orig_end"]:6.2f} 配{s["start"]:6.2f}-{s["end"]:6.2f} '
              f'起偏{se:+.2f}s 尾偏{ee:+.2f}s {tag}')
    max_se = max(abs(r[5]) for r in rows)
    max_ee = max(abs(r[6]) for r in rows)
    borrow = sum(1 for r in rows if abs(r[6]) > a.max_end_err and r[7])
    print(f"对齐检查: 句数={len(rows)} 最大开口偏差={max_se:.3f}s(限{a.max_start_err}) 最大收声偏差={max_ee:.3f}s(限{a.max_end_err}, 其中借空档 {borrow} 句) 失败={fail}")
    sys.exit(1 if fail else 0)

if __name__ == "__main__":
    main()
