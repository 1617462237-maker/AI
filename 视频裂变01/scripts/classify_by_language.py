#!/usr/bin/env python3
"""
classify_by_language.py -- 按语种把视频归档进「印尼语 / 泰语 / 英语 …」子文件夹

判定链路全部本地跑，不联网：
    ffmpeg 抽 1~2 段音轨 -> vibe-server.exe (whisper.cpp) 转写 -> langid 打分 -> 中文语种名

默认只出报告不动文件；加 --apply 才真归档（默认移动，--copy 改成复制）。

用法:
    # 1) 先看报告（不动文件）
    python classify_by_language.py "C:\\...\\东南亚小剧场+封面裂变"

    # 2) 确认后归档
    python classify_by_language.py "C:\\...\\东南亚小剧场+封面裂变" --apply

    # 3) 素材里印尼/马来混用、想一律算印尼语
    python classify_by_language.py <目录> --apply --default-lang 印尼语

    # 4) 只测一条
    python classify_by_language.py <某个.mp4>

选项:
    --apply            真执行（默认 dry-run）
    --copy             复制而非移动
    --out <目录>       归档根目录（默认就是输入目录）
    --recursive        递归扫子目录（已在语种目录里的会自动跳过）
    --jobs N           并行数（默认 3；GPU 同时跑太多会抢显存）
    --min-conf F       置信度门槛（默认 0.55，低于就算未识别）
    --windows N        每条最多抽几段音频（默认 2，段长 15 秒）
    --default-lang X   未识别/短句时的兜底语种，可写 "印尼语" 或 "id"
    --no-cache         不复用 .lang_cache.json
    --report <路径>    报告 JSON 输出位置
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import langid  # noqa: E402

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".wmv", ".m4v", ".ts"}
LABEL_RE = re.compile(r"^(" + "|".join(sorted(map(re.escape, langid.FOLDER_LABELS), key=len, reverse=True)) + r")(-|$)")


def resolve_label(text: str | None) -> str | None:
    if not text:
        return None
    if text in langid.CODE_BY_LABEL:
        return text
    if text in langid.LABELS:
        return langid.LABELS[text]
    low = text.lower()
    if low in langid.LABELS:
        return langid.LABELS[low]
    raise SystemExit(f"未知语种: {text}（可用: {', '.join(langid.FOLDER_LABELS)}）")


def in_lang_folder(p: Path, root: Path) -> bool:
    """已经在「印尼语/」「印尼语-xxx/」这种目录里的文件，不重复归档。"""
    try:
        rel = p.relative_to(root)
    except ValueError:
        return False
    return any(LABEL_RE.match(part) for part in rel.parts[:-1])


def scan(inputs: list[str], root: Path, recursive: bool) -> list[Path]:
    files: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_file() and p.suffix.lower() in VIDEO_EXT:
            files.append(p)
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            files += [f for f in it if f.is_file() and f.suffix.lower() in VIDEO_EXT]
    seen, out = set(), []
    for f in sorted(files):
        key = str(f).lower()
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def unique_target(dst: Path) -> Path:
    if not dst.exists():
        return dst
    stem, suf = dst.stem, dst.suffix
    for i in range(1, 1000):
        cand = dst.with_name(f"{stem} ({i}){suf}")
        if not cand.exists():
            return cand
    raise RuntimeError(f"目标名冲突过多: {dst}")


def main() -> int:
    ap = argparse.ArgumentParser(description="按语种归档视频（本地 ASR，不联网）")
    ap.add_argument("inputs", nargs="+", help="视频文件或目录")
    ap.add_argument("--out", default=None, help="归档根目录（默认=输入目录）")
    ap.add_argument("--apply", action="store_true", help="真执行（默认只出报告）")
    ap.add_argument("--copy", action="store_true", help="复制而非移动")
    ap.add_argument("--recursive", action="store_true", help="递归扫子目录")
    ap.add_argument("--jobs", type=int, default=3, help="并行识别数（默认3）")
    ap.add_argument("--min-conf", type=float, default=0.55, help="置信度门槛（默认0.55）")
    ap.add_argument("--min-evidence", type=int, default=2, help="至少命中几个特征词（默认2）")
    ap.add_argument("--windows", type=int, default=2, help="每条最多抽几段音频（默认2）")
    ap.add_argument("--window-sec", type=float, default=15.0)
    ap.add_argument("--threads", type=int, default=6, help="whisper 线程数（默认6）")
    ap.add_argument("--default-lang", default=None, help="未识别时的兜底语种，如 印尼语 / id")
    ap.add_argument("--model", default=None, help="ggml 模型路径（默认自动找）")
    ap.add_argument("--server", default=None, help="vibe-server.exe 路径（默认自动找）")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--report", default=None, help="报告 JSON 路径")
    args = ap.parse_args()

    root = Path(args.out or (args.inputs[0] if Path(args.inputs[0]).is_dir() else Path(args.inputs[0]).parent))
    if LABEL_RE.match(root.name) and not args.out:
        print(f"「{root.name}」本身就是语种目录，不用再分（要重判请显式传 --out）")
        return 0
    files = scan(args.inputs, root, args.recursive)
    files = [f for f in files if not in_lang_folder(f, root)]
    if not files:
        print("没有待归档的视频（可能都已在语种目录里了）")
        return 0

    model = langid.find_model(args.model)
    server = langid.find_server(args.server)
    default_label = resolve_label(args.default_lang)
    default_code = langid.CODE_BY_LABEL.get(default_label) if default_label else None

    cache_path = root / ".lang_cache.json"
    cache: dict = {}
    if cache_path.is_file() and not args.no_cache:
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    print(f"模型 {model.name} | 引擎 {server.name} | 待判 {len(files)} 条 | "
          f"{'执行' if args.apply else '仅报告（加 --apply 才动文件）'}")
    if default_label:
        print(f"兜底语种 {default_label}（证据不足时用它）")
    print("-" * 78)

    results: list[langid.LangResult] = []
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = {
            ex.submit(
                langid.detect_cached, f, cache,
                model=model, server=server, max_windows=args.windows,
                window_sec=args.window_sec, threads=args.threads,
                min_conf=args.min_conf, min_evidence=args.min_evidence,
                default_code=default_code,
            ): f for f in files
        }
        for fu in as_completed(futs):
            f = futs[fu]
            done += 1
            try:
                r = fu.result()
            except Exception as e:  # 单条失败不拖垮整批
                r = langid.LangResult(str(f), default_code, langid.lang_label(default_code),
                                      0.0, 0, f"error: {str(e)[:80]}")
            results.append(r)
            print(f"[{done:>3}/{len(files)}] {r.label:<6} conf={r.conf:.2f} ev={r.evidence:<3} "
                  f"{f.name[:64]}")

    if not args.no_cache:
        try:
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    groups: dict[str, list[langid.LangResult]] = {}
    for r in results:
        groups.setdefault(r.label, []).append(r)

    print("-" * 78)
    for label, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f"{label:<8} {len(items):>4} 条")

    moved = 0
    if args.apply:
        print("-" * 78)
        for label, items in sorted(groups.items()):
            if label == "未识别":
                print(f"未识别 {len(items)} 条留在原处（可加 --default-lang 兜底后重跑）")
                continue
            dst_dir = root / label
            dst_dir.mkdir(parents=True, exist_ok=True)
            for r in items:
                src = Path(r.path)
                if not src.exists():
                    continue
                dst = unique_target(dst_dir / src.name)
                try:
                    if args.copy:
                        shutil.copy2(src, dst)
                        ok = dst.stat().st_size == src.stat().st_size
                    else:
                        size = src.stat().st_size
                        shutil.move(str(src), str(dst))
                        ok = dst.exists() and dst.stat().st_size == size
                except Exception as e:
                    print(f"  ! {src.name} -> {label} 失败: {e}")
                    continue
                if ok:
                    moved += 1
                else:
                    print(f"  ! {src.name} -> {label} 校验失败（大小不一致）")
        print(f"归档完成: {moved} 条{'已复制' if args.copy else '已移动'}进语种目录")

    report_path = Path(args.report) if args.report else (root / "language_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "root": str(root), "applied": bool(args.apply), "copy": bool(args.copy),
        "min_conf": args.min_conf, "default_lang": default_label,
        "total": len(results),
        "groups": {k: len(v) for k, v in groups.items()},
        "items": [r.as_dict() for r in sorted(results, key=lambda x: x.path)],
    }
    try:
        report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"报告: {report_path}")
    except Exception as e:
        print(f"报告写入失败: {e}")

    unknown = len(groups.get("未识别", []))
    return 0 if unknown == 0 or default_label else 2


if __name__ == "__main__":
    raise SystemExit(main())
