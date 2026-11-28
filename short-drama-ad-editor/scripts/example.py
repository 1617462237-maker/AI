#!/usr/bin/env python3
"""Reusable, non-overwriting short-drama clip renderer and voiced CTA appender."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def binaries():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            pass
    if not ffmpeg:
        raise RuntimeError("Install ffmpeg or imageio-ffmpeg")
    return ffmpeg, ffprobe


FFMPEG, FFPROBE = binaries()


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{cmd[0]} failed ({p.returncode}): {p.stderr[-1800:]}")
    return p


def probe(path):
    if not path.is_file():
        raise FileNotFoundError(path)
    if FFPROBE:
        data = json.loads(run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]).stdout)
        video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
        if video is None:
            raise ValueError(f"No video stream: {path}")
        return dict(duration=float(data["format"]["duration"]), width=int(video["width"]),
                    height=int(video["height"]), audio=any(s["codec_type"] == "audio" for s in data["streams"]))
    import cv2
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    inspected = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    result = dict(duration=cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps if fps else 0,
                  width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                  height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                  audio="Audio:" in inspected.stderr)
    cap.release()
    if not result["duration"]:
        raise ValueError(f"Cannot probe: {path}")
    return result


def load(edl, max_seconds):
    items = json.loads(edl.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or not items:
        raise ValueError("EDL must be a nonempty JSON array")
    seen = set()
    source_specs = {}
    for i, item in enumerate(items, 1):
        for key in ("episode", "index", "source", "start", "end", "beat"):
            if key not in item:
                raise ValueError(f"Item {i} missing {key}")
        source = Path(item["source"]).resolve()
        if source not in source_specs:
            source_specs[source] = probe(source)
        spec = source_specs[source]
        start, end = float(item["start"]), float(item["end"])
        if not 0 <= start < end <= spec["duration"] + .05:
            raise ValueError(f"Invalid range at item {i}: {start}-{end}, source {spec['duration']:.3f}s")
        if end - start > max_seconds + 1e-6:
            raise ValueError(f"Item {i} exceeds {max_seconds} seconds")
        if spec["audio"] is False:
            raise ValueError(f"Source has no audio: {source}")
        key = (str(item["episode"]), int(item["index"]))
        if key in seen:
            raise ValueError(f"Duplicate episode/index {key}")
        seen.add(key)
        item["source"] = str(source)
    print("EDL", len(items), "clips; per episode", dict(sorted(Counter(str(x["episode"]) for x in items).items())))
    return items


def clip_name(item):
    ep = str(item["episode"])
    return f"FA_{ep}_{int(item['index']):02}_{float(item['start']):06.2f}-{float(item['end']):06.2f}.mp4"


def output_path(item, clips_dir, mode):
    src_name = clip_name(item)
    return clips_dir / (src_name if mode == "render" else Path(src_name).stem + "_CTA.mp4")


def write_index(items, output_dir):
    index = output_dir / "clip_index.csv"
    with index.open("x", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["episode", "index", "start", "end", "duration", "beat", "dialogue", "filename"])
        for it in items:
            writer.writerow([it["episode"], it["index"], it["start"], it["end"],
                             round(float(it["end"]) - float(it["start"]), 3), it["beat"],
                             it.get("dialogue", ""), clip_name(it)])
    return index


def atomic_render(dst, cmd):
    tmp = dst.with_name(dst.stem + ".part.mp4")
    if dst.exists() or tmp.exists():
        raise FileExistsError(f"Refusing overwrite: {dst} / {tmp}")
    try:
        run(cmd + [str(tmp)])
        if tmp.stat().st_size < 15000:
            raise RuntimeError(f"Unexpectedly small output: {tmp}")
        tmp.rename(dst)
    finally:
        if tmp.exists():
            tmp.unlink()
    return dst


def render_clip(item, out_dir):
    duration = float(item["end"]) - float(item["start"])
    dst = output_path(item, out_dir, "render")
    return atomic_render(dst, [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                               "-ss", str(item["start"]), "-i", item["source"], "-t", str(duration),
                               "-map", "0:v:0", "-map", "0:a:0", "-vf", "fps=30,format=yuv420p",
                               "-af", f"afade=t=in:st=0:d=0.03,afade=t=out:st={max(0,duration-.03):.3f}:d=0.03",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                               "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k",
                               "-movflags", "+faststart"])


def append_clip(item, clips_dir, out_dir, cta, voice, cta_seconds, cta_audio):
    src = output_path(item, clips_dir, "render")
    spec = probe(src)
    w, h = spec["width"], spec["height"]
    if w % 2 or h % 2:
        raise ValueError(f"Odd video dimensions require manual review: {src}")
    dst = output_path(item, out_dir, "append")
    has_bg = cta_audio is True
    inputs = ["-i", str(src), "-i", str(cta), "-i", str(voice)]
    if not has_bg:
        inputs += ["-f", "lavfi", "-t", str(cta_seconds), "-i", "anullsrc=r=44100:cl=stereo"]
    bg = "[1:a]" if has_bg else "[3:a]"
    # concat filtergraph intentionally re-encodes for heterogeneous source codecs.
    chain = (f"[0:v]fps=30,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v0];"
             f"[1:v]fps=30,scale={w}:{h}:force_original_aspect_ratio=decrease,"
             f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,trim=duration={cta_seconds},"
             "setpts=PTS-STARTPTS,format=yuv420p[v1];"
             f"[0:a]aresample=44100:async=1:first_pts=0,aformat=channel_layouts=stereo,"
             "afade=t=in:st=0:d=0.03,asetpts=PTS-STARTPTS[a0];"
             f"{bg}aresample=44100,aformat=channel_layouts=stereo,volume=.50,"
             f"atrim=0:{cta_seconds},asetpts=PTS-STARTPTS[bg];"
             "[2:a]aresample=44100,aformat=channel_layouts=stereo,volume=2.8,"
             f"adelay=150|150,apad,atrim=0:{cta_seconds},asetpts=PTS-STARTPTS[vo];"
             f"[bg][vo]amix=inputs=2:duration=first:dropout_transition=0,"
             f"atrim=0:{cta_seconds},alimiter=limit=0.95,asetpts=PTS-STARTPTS[a1];"
             "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
    return atomic_render(dst, [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                               *inputs, "-filter_complex", chain, "-map", "[v]", "-map", "[a]",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                               "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2",
                               "-b:a", "128k", "-movflags", "+faststart"])


def process(items, workers, fn):
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_map = {executor.submit(fn, item): item for item in items}
        for i, future in enumerate(as_completed(future_map), 1):
            try:
                future.result()
            except Exception as exc:
                errors.append(f"{future_map[future]['episode']}-{future_map[future]['index']}: {exc}")
            if i % 20 == 0 or i == len(items):
                print(f"Processed {i}/{len(items)}", flush=True)
    if errors:
        raise RuntimeError(f"{len(errors)} failed: {errors[:5]}")


def validate(items, clips_dir, out_dir, cta_seconds):
    issues = []
    for item in items:
        src = output_path(item, clips_dir, "render")
        dst = output_path(item, out_dir, "append")
        try:
            a, b = probe(src), probe(dst)
            if (a["width"], a["height"]) != (b["width"], b["height"]):
                issues.append(f"{dst.name}: resolution mismatch")
            if abs(b["duration"] - a["duration"] - cta_seconds) > .25:
                issues.append(f"{dst.name}: duration {b['duration']:.3f}, source {a['duration']:.3f}")
            if b["audio"] is False:
                issues.append(f"{dst.name}: missing audio")
            import cv2
            cap = cv2.VideoCapture(str(dst))
            frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, frame_count - 10))
            ok, frame = cap.read()
            cap.release()
            if not ok or frame is None or frame.mean() < 4:
                issues.append(f"{dst.name}: final frame unreadable/black")
        except Exception as exc:
            issues.append(f"{dst.name}: {exc}")
    total = len(list(out_dir.glob("*_CTA.mp4")))
    if total != len(items):
        issues.append(f"Found {total} outputs; expected {len(items)}")
    result = {"expected": len(items), "found": total, "issues": issues}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if issues:
        raise SystemExit(1)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for mode in ("render", "append", "validate"):
        p = sub.add_parser(mode)
        p.add_argument("--edl", required=True, type=Path)
        p.add_argument("--max-seconds", type=float, default=5.0)
        p.add_argument("--clips-dir", type=Path)
        p.add_argument("--out-dir", required=True, type=Path)
        p.add_argument("--cta-seconds", type=float, default=5.0)
        if mode != "validate":
            p.add_argument("--workers", type=int, default=4)
            p.add_argument("--dry-run", action="store_true")
        if mode == "append":
            p.add_argument("--cta", required=True, type=Path)
            p.add_argument("--voice", required=True, type=Path)
    args = parser.parse_args()
    items = load(args.edl, args.max_seconds)
    if args.action in ("append", "validate") and args.clips_dir is None:
        parser.error("--clips-dir is required for append/validate")
    if args.action == "validate":
        validate(items, args.clips_dir, args.out_dir, args.cta_seconds)
        return
    if args.workers < 1 or args.cta_seconds <= 0:
        parser.error("--workers and --cta-seconds must be positive")
    if args.action == "append":
        cta = probe(args.cta)
        if cta["duration"] + .05 < args.cta_seconds:
            raise ValueError("CTA video shorter than requested --cta-seconds")
        if not args.voice.is_file():
            raise FileNotFoundError(args.voice)
        if FFPROBE:
            voice = json.loads(run([FFPROBE, "-v", "error", "-show_format", "-of", "json", str(args.voice)]).stdout)
            if float(voice["format"]["duration"]) + .15 > args.cta_seconds:
                raise ValueError("Voice is longer than CTA; shorten it or extend the end card")
    mode = args.action
    for item in items:
        dest = output_path(item, args.out_dir, mode)
        if dest.exists() or dest.with_name(dest.stem + ".part.mp4").exists():
            raise FileExistsError(f"Destination already present: {dest}")
        if mode == "append" and not output_path(item, args.clips_dir, "render").exists():
            raise FileNotFoundError(output_path(item, args.clips_dir, "render"))
    if args.dry_run:
        print("Dry run passed; no files written")
        return
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if mode == "render":
        process(items, args.workers, lambda x: render_clip(x, args.out_dir))
        print("Index:", write_index(items, args.out_dir))
    else:
        process(items, args.workers, lambda x: append_clip(x, args.clips_dir, args.out_dir,
                                                             args.cta, args.voice, args.cta_seconds, cta["audio"]))
    print("Completed", mode, len(items), "files in", args.out_dir)


if __name__ == "__main__":
    main()
