# -*- coding: utf-8 -*-
"""全片逐帧扫描非字幕文字，生成补漏打码区，写入 config 的 extra_blur_regions。

比 auto_leftover 的稀疏采样彻底：每帧都 OCR，任何短暂出现的场景文字
（角色名标签、手机屏、片尾广告卡、底部剧名）都不会漏。
GPU 下 473 帧约 33 秒/条。

判据与 verify.py 对齐：
- 字幕 = 中心在 subtitle_center ± 75 且宽度 > 30% 画面宽的成行文字
- CTA = 中心落在 cta center ± 60 且 x 在 ±250 内
- 其余检出一律当"需要打码的文字"

用法：
  python scan_all_text.py --workdir <条目的 workdir> --th <config_th.json> --id <config_id.json>
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2
from common import get_ocr, load_json

CONF_MIN = 0.45
IOU_MERGE = 0.45


def iou(a, b):
    x0 = max(a[0], b[0]); y0 = max(a[1], b[1])
    x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / max(1, ua)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True, help="含 normalized.mp4 和 config.resolved.json 的目录")
    ap.add_argument("--configs", nargs="+", required=True, help="要写入 extra_blur_regions 的 config 文件")
    ap.add_argument("--conf", type=float, default=CONF_MIN)
    a = ap.parse_args()

    cfg = load_json(os.path.join(a.workdir, "config.resolved.json"))
    src = cfg["src"]
    n = int(cfg["total_frames"])
    W, H = 720, 1280
    sub_c = cfg["subtitle"]["style"]["center"]
    cta_c = cfg["cta"]["style"]["center"] if cfg.get("cta", {}).get("enabled", True) else None
    # 已有打码区（字幕/贴片/上一轮补漏），时间+空间都重叠的不重复加
    # 只把"基础区域"（字幕/贴片/自动补漏）当已覆盖，忽略上一轮本工具写入的补漏，
    # 否则重扫时会被自己的旧结果挡住，且容易累积重复区域
    exist = [r for r in cfg.get("blur_regions", [])
             if not r.get("note", "").startswith("全片扫描")]

    def covered(b, f):
        for r in exist:
            # 严格按帧区间判断（不加宽容）：compose 只在声明区间打码，
            # 宽容 5 帧会误判"字幕区间之间的空隙帧"已被覆盖
            if not (r.get("from", 0) <= f <= r.get("to", n)):
                continue
            x0 = max(b[0], r["x0"]); x1 = min(b[2], r["x1"])
            y0 = max(b[1], r["y0"]); y1 = min(b[3], r["y1"])
            if x1 > x0 and y1 > y0:
                inter = (x1 - x0) * (y1 - y0)
                if inter / max(1, (b[2] - b[0]) * (b[3] - b[1])) > 0.5:
                    return True
        return False

    ocr = get_ocr()
    hits = []
    cap = cv2.VideoCapture(src)
    i = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        res, _ = ocr(fr)
        for it in (res or []):
            conf = float(it[2])
            if conf < a.conf:
                continue
            xs = [p[0] for p in it[0]]; ys = [p[1] for p in it[0]]
            b = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
            bw, bh = b[2] - b[0], b[3] - b[1]
            if bw < 14 or bh < 10:
                continue
            if bw > 0.90 * W or bh > 0.18 * H:
                continue
            cy = (b[1] + b[3]) / 2
            cx = (b[0] + b[2]) / 2
            # 字幕：中心贴近 subtitle_center 且是宽行
            if abs(cy - sub_c[1]) < 75 and bw > 0.30 * W:
                continue
            # CTA
            if cta_c and abs(cy - cta_c[1]) < 60 and abs(cx - cta_c[0]) < 250:
                continue
            if covered(b, i):
                continue
            hits.append((i, b, conf, it[1].strip()))
        i += 1
    cap.release()

    clusters = []
    for f, b, c, t in hits:
        for cl in clusters:
            if iou(b, cl["bbox"]) > IOU_MERGE:
                cl["items"].append((f, b, c, t))
                bb = cl["bbox"]
                cl["bbox"] = [min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3])]
                break
        else:
            clusters.append(dict(bbox=list(b), items=[(f, b, c, t)]))

    out = []
    for cl in clusters:
        fs = sorted(set(x[0] for x in cl["items"]))
        mx = max(x[2] for x in cl["items"])
        if len(fs) < 2 and mx < 0.60:
            continue
        bb = cl["bbox"]
        f0 = max(0, fs[0] - 10)
        f1 = min(n - 1, fs[-1] + 10)
        # 与字幕区同一水平带（纵向重叠 > 50%）的文字是常驻元素（底部剧名、水印），
        # 它只在字幕间隙被检出，但实际全片都在——按全片打码，否则缝隙帧会漏。
        band_like = False
        for r in exist:
            if not r.get("note", "").startswith("字幕"):
                continue
            oy0 = max(bb[1], r["y0"]); oy1 = min(bb[3], r["y1"])
            if oy1 > oy0 and (oy1 - oy0) / max(1, bb[3] - bb[1]) > 0.5:
                band_like = True
                break
        # 只对"窄条状"文字做全片打码（剧名/水印通常 < 40px 高）。
        # 高框（> 12% 画面高）多半是字幕多行块或道具文字，按检出时间打码即可，
        # 否则会在画面中部永久糊掉一大块。
        if band_like and (bb[3] - bb[1]) <= 0.12 * H:
            f0, f1 = 0, n - 1
        else:
            band_like = False
        out.append(dict(x0=max(0, bb[0] - 10), x1=min(W, bb[2] + 10),
                        y0=max(0, bb[1] - 8), y1=min(H, bb[3] + 8), feather=0,
                        **{"from": f0, "to": f1},
                        note=f"全片扫描:{len(fs)}帧{'(全片)' if band_like else ''}:{cl['items'][0][3][:12]}"))
    print(f"{os.path.basename(a.workdir)}: 扫描 {n} 帧，检出 {len(out)} 处")
    for o in out:
        print(f"   {o['note']}  x{o['x0']}-{o['x1']} y{o['y0']}-{o['y1']} f{o['from']}-{o['to']}")

    for cp in a.configs:
        d = json.load(open(cp, encoding="utf-8"))
        old = d.get("extra_blur_regions", [])
        # 合并：保留人工/上一轮的，追加新的（同 bbox 的跳过）
        merged = list(old)
        for o in out:
            if any(iou([o["x0"], o["y0"], o["x1"], o["y1"]],
                       [x["x0"], x["y0"], x["x1"], x["y1"]]) > 0.5 for x in merged):
                continue
            merged.append({k: o[k] for k in ("x0", "x1", "y0", "y1", "feather", "from", "to", "note")})
        d["extra_blur_regions"] = merged
        json.dump(d, open(cp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"   已写入 {os.path.basename(cp)}: extra_blur_regions={len(merged)}")


if __name__ == "__main__":
    main()
