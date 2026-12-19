# -*- coding: utf-8 -*-
"""用 Chromium 渲染目标语言字幕 + 顶部 CTA 透明图层（复杂文字排版靠 HarfBuzz）"""
import argparse, base64, os, sys
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_json, save_json, lang_profile, probe_video

JS_TEXT = r"""
async (job) => {
  await document.fonts.load(job.weight + ' ' + job.size + 'px "' + job.font + '"');
  const c = document.createElement('canvas'); c.width = job.W; c.height = job.H;
  const ctx = c.getContext('2d');
  // 字幕：字号固定（用户要求"字号别变小"），超宽换行最多 2 行，仍放不下才截断加省略号。
  // CTA：job.shrink=true 时允许逐级缩小字号直到 2 行放得下，绝不允许截断 CTA 文字
  //（2026-12-19 实测印尼语 CTA 被截成 "…episode berikutnya…"，丢了 "secara gratis"）。
  const MAXLINES = 2;
  const wrapAt = (sz) => {
    ctx.font = job.weight + ' ' + sz + 'px "' + job.font + '"';
    const text = job.text;
    if (!job.maxW || ctx.measureText(text).width + job.stroke <= job.maxW) return [text];
    const lines = [];
    let cur = '';
    const push = () => { if (cur) { lines.push(cur); cur = ''; } };
    for (const w of text.split(' ')) {
      const t = cur ? cur + ' ' + w : w;
      if (ctx.measureText(t).width + job.stroke <= job.maxW) { cur = t; continue; }
      push();
      if (ctx.measureText(w).width + job.stroke > job.maxW) {
        let seg = '';
        for (const ch of w) {
          if (ctx.measureText(seg + ch).width + job.stroke > job.maxW) { lines.push(seg); seg = ch; }
          else seg += ch;
        }
        cur = seg;
      } else { cur = w; }
    }
    push();
    return lines;
  };
  let size = job.size;
  let lines = wrapAt(size);
  if (job.shrink) {
    const minSize = job.minSize || 18;
    while (lines.length > MAXLINES && size > minSize) { size -= 1; lines = wrapAt(size); }
  }
  let truncated = false;
  if (lines.length > MAXLINES) {
    lines.length = MAXLINES;
    let last = lines[MAXLINES - 1];
    while (last.length > 1 && ctx.measureText(last + '…').width + job.stroke > job.maxW) last = last.slice(0, -1);
    lines[MAXLINES - 1] = last + '…';
    truncated = true;
  }
  const lh = size * 1.22;
  const draw = (cx, cy) => {
    ctx.clearRect(0, 0, job.W, job.H);
    ctx.font = job.weight + ' ' + size + 'px "' + job.font + '"';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    lines.forEach((ln, i) => {
      const y = cy + (i - (lines.length - 1) / 2) * lh;
      if (job.stroke > 0) { ctx.lineWidth = job.stroke; ctx.strokeStyle = job.strokeColor; ctx.strokeText(ln, cx, y); }
      ctx.fillStyle = job.fillColor; ctx.fillText(ln, cx, y);
    });
  };

  draw(job.W / 2, job.H / 2);
  const d = ctx.getImageData(0, 0, job.W, job.H).data;
  let x0 = job.W, x1 = -1, y0 = job.H, y1 = -1;
  for (let y = 0; y < job.H; y++) for (let x = 0; x < job.W; x++) {
    if (d[(y * job.W + x) * 4 + 3] > 8) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  }
  const dx = job.tx - (x0 + x1) / 2, dy = job.ty - (y0 + y1) / 2;
  draw(job.W / 2 + dx, job.H / 2 + dy);
  const d2 = ctx.getImageData(0, 0, job.W, job.H).data;
  let a0 = job.W, a1 = -1, b0 = job.H, b1 = -1;
  for (let y = 0; y < job.H; y++) for (let x = 0; x < job.W; x++) {
    if (d2[(y * job.W + x) * 4 + 3] > 8) { if (x < a0) a0 = x; if (x > a1) a1 = x; if (y < b0) b0 = y; if (y > b1) b1 = y; }
  }
  return { size: size, bbox: [a0, b0, a1, b1], truncated: truncated, dataUrl: c.toDataURL('image/png') };
}
"""


def save_layer(res, out_dir, name):
    with open(os.path.join(out_dir, name + ".png"), "wb") as f:
        f.write(base64.b64decode(res["dataUrl"].split(",", 1)[1]))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    cfg = load_json(a.config)
    sched = load_json(a.schedule)["sched"]
    prof = lang_profile(cfg["lang"])
    info = probe_video(cfg["src"])
    W, H = info["width"], info["height"]
    os.makedirs(a.out_dir, exist_ok=True)

    sub_style = dict(fill="#FFFFFF", stroke="#000000", stroke_width=8,
                     font_size=42, max_width=int(W * 0.92), center=[W // 2, int(H * 0.66)])
    sub_style.update(cfg.get("subtitle", {}).get("style", {}))
    cta_cfg = cfg.get("cta", {})
    cta_on = cta_cfg.get("enabled", True)
    cta_text = cta_cfg.get("text") or prof["cta"]
    cta_style = dict(fill="#FFE600", stroke="#000000", stroke_width=6,
                     font_size=32, max_width=int(W * 0.5), center=[W // 2, 53])
    cta_style.update(cta_cfg.get("style", {}))
    font = sub_style.pop("font", prof["font"])

    meta = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H})
        page.set_content("<html><body></body></html>")
        for i, s in enumerate(sched):
            job = dict(text=s["text"], size=sub_style["font_size"], weight="bold",
                       maxW=sub_style["max_width"], stroke=sub_style["stroke_width"],
                       fillColor=sub_style["fill"], strokeColor=sub_style["stroke"],
                       tx=sub_style["center"][0], ty=sub_style["center"][1],
                       W=W, H=H, font=font)
            res = save_layer(page.evaluate(JS_TEXT, job), a.out_dir, s.get("key", f"L{i+1:02d}"))
            s["key"] = s.get("key", f"L{i+1:02d}")
            s["size"] = res["size"]; s["bbox"] = res["bbox"]
            s["truncated"] = bool(res.get("truncated", False))
            print(f'{s["key"]} size={res["size"]:.1f} bbox={[round(v) for v in res["bbox"]]} frames={s["sub_f0"]}-{s["sub_f1"]}'
                  + (" [截断]" if s["truncated"] else ""))
        # 合并句后 sched 可能缺某些原始句 key，但原声版字幕时间轴仍会用到 → 补渲染
        rendered = {s.get("key") for s in sched}
        for ln in cfg.get("lines", []):
            k = ln.get("key")
            if not k or k in rendered:
                continue
            job = dict(text=ln["text"], size=sub_style["font_size"], weight="bold",
                       maxW=sub_style["max_width"], stroke=sub_style["stroke_width"],
                       fillColor=sub_style["fill"], strokeColor=sub_style["stroke"],
                       tx=sub_style["center"][0], ty=sub_style["center"][1],
                       W=W, H=H, font=font)
            res = save_layer(page.evaluate(JS_TEXT, job), a.out_dir, k)
            print(f'extra {k} size={res["size"]:.1f} bbox={[round(v) for v in res["bbox"]]}')
        if cta_on:
            job = dict(text=cta_text, size=cta_style["font_size"], weight="bold",
                       maxW=cta_style["max_width"], stroke=cta_style["stroke_width"],
                       fillColor=cta_style["fill"], strokeColor=cta_style["stroke"],
                       tx=cta_style["center"][0], ty=cta_style["center"][1],
                       W=W, H=H, font=font, shrink=True, minSize=18)
            res = save_layer(page.evaluate(JS_TEXT, job), a.out_dir, "cta")
            meta["cta"] = dict(text=cta_text, size=res["size"], bbox=res["bbox"],
                               truncated=bool(res.get("truncated", False)),
                               frames=cta_cfg.get("frames", [0, None]))
            print("cta", res["size"], [round(v) for v in res["bbox"]], cta_text,
                  " [截断!]" if res.get("truncated") else "")
        browser.close()
    save_json(os.path.join(a.out_dir, "meta.json"), dict(sched=sched, meta=meta))


if __name__ == "__main__":
    main()
