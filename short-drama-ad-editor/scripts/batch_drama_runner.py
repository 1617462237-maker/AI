#!/usr/bin/env python3
"""v2.3 多剧批量并行编排器 batch_drama_runner.py
====================================================

在 pipeline_orchestrator 之上增加「多剧」维度：扫描源父目录、逐剧自动分辨语言、
独立 init、剧间子进程隔离、稳定优先（默认串行，可选 --jobs 受控并行）、断点续跑、状态汇总。

设计原则（对齐 V2.3「稳定优先、并行次要」）：
  1. 语言自动分辨：复用 cta_localization.resolve_language，绝不在批量层降级英语；
     库外语言 → pending_translation（标记阻断，等待补译文）。
  2. 剧间隔离：每部剧走独立 edit 目录 + 独立子进程，单剧崩溃不影响其他剧。
  3. 稳定优先：默认串行；--jobs N 只做剧级并发，单剧内部仍按稳定顺序串行。
  4. 全局 worker 预算：per_drama_workers = max(1, total_workers // jobs)，收敛 CPU。
  5. 断点续跑：每步子命令幂等（pipeline 内部 .part+原子写+侧车缓存），重跑不重做。

用法:
  python batch_drama_runner.py scan --parent "C:/path/to/dramas" [--manifest batch.json]
  python batch_drama_runner.py init --parent "C:/path/to/dramas" --date 2026.12.02 [--abbr SYY] [--jobs N] [--no-tts] [--output "C:/path/to/export"]
  python batch_drama_runner.py run  --parent "C:/path/to/dramas" [--jobs N] [--workers 8] [--stages bg,render,freeze,concat,audit,deliver]
  python batch_drama_runner.py status --parent "C:/path/to/dramas" [--json]
"""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
PIPELINE = SCRIPT_DIR / "pipeline_orchestrator.py"

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
MANIFEST_NAME = ".batch_manifest.json"

# run 阶段定义：稳定顺序（后台母版 → 渲染 → 定格尾 → 拼接 → 审计 → 交付）
STAGES = ("background", "render", "freeze", "concat", "audit", "deliver")
STAGE_LABELS = {
    "background": "轨道B/C 片尾母版+封面规格",
    "render": "轨道D 渲染高光",
    "freeze": "轨道D 定格尾",
    "concat": "轨道D 拼接200条",
    "audit": "轨道E 审计",
    "deliver": "轨道E 交付",
}


# ── 基础工具 ──────────────────────────────────────────────────────────────

def _detect_language(drama_dir):
    """复用 cta_localization 自动分辨语种，返回结构化 dict（绝不抛错）。"""
    from cta_localization import resolve_language
    return resolve_language(drama_dir)


def _is_drama_dir(path):
    """子目录顶层含视频文件且不是 edit/导出 目录，视为一部剧。"""
    if not path.is_dir():
        return False
    if path.name in ("edit", "export", "导出") or "导出" in path.name:
        return False
    return any(p.is_file() and p.suffix.lower() in VIDEO_EXTS for p in path.iterdir())


def discover_dramas(parent):
    """扫描父目录，返回按名称排序的剧目录列表。"""
    parent = Path(parent)
    if not parent.is_dir():
        raise ValueError(f"父目录不存在: {parent}")
    return sorted([p for p in parent.iterdir() if _is_drama_dir(p)], key=lambda p: p.name.casefold())


def load_manifest(parent, manifest=None):
    path = Path(manifest) if manifest else Path(parent) / MANIFEST_NAME
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_manifest(parent, data, manifest=None):
    path = Path(manifest) if manifest else Path(parent) / MANIFEST_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def _run_subprocess(cmd, cwd=None):
    """执行一个子进程，返回 (returncode, stdout, stderr)。任何异常不抛出。"""
    try:
        p = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", f"子进程异常: {exc}"


# ── 扫描 ──────────────────────────────────────────────────────────────────

def cmd_scan(args):
    dramas = discover_dramas(args.parent)
    manifest = load_manifest(args.parent, args.manifest)
    rows = []
    for d in dramas:
        lang = _detect_language(d)
        rows.append({
            "drama": d.name,
            "path": str(d),
            "language": lang.get("code"),
            "locale": lang.get("locale"),
            "status": lang.get("status"),
            "source": lang.get("source"),
            "reason": lang.get("reason"),
        })
    manifest["dramas"] = rows
    manifest["scanned_at"] = None  # 由调用方置时间；避免 import datetime 分歧
    try:
        from datetime import datetime
        manifest["scanned_at"] = datetime.now().isoformat()
    except ImportError:
        pass
    save_manifest(args.parent, manifest, args.manifest)

    print(f"发现 {len(rows)} 部剧:")
    print("-" * 78)
    for r in rows:
        status = r["status"]
        mark = {"ok": "✅", "default_english": "🟡", "pending_translation": "⛔", "conflict": "⚠️"}.get(status, "❓")
        lang = r["language"] or r.get("reason") or "?"
        print(f"  {mark} {r['drama']}  →  {lang}  [{status}]")
    print("-" * 78)
    if any(r["status"] in ("pending_translation", "conflict") for r in rows):
        print("⚠️  存在待补译文/冲突语种，init/run 会将其标记为阻断，绝不降级英语。")
    return rows


# ── 初始化 ────────────────────────────────────────────────────────────────

def _init_one(drama_dir, date, abbr, workers, no_tts, manifest_row, output_dir=None):
    """单剧 init（子进程调用 pipeline init）。语言按 manifest 中的检测结果传递。

    output_dir 为导出父目录；缺省回退到源父目录（每剧导出到 <output>/<剧名>-导出）。
    """
    lang_status = manifest_row.get("status")
    code = manifest_row.get("language")
    out_parent = Path(output_dir) if output_dir else drama_dir.parent
    cmd = [
        sys.executable, str(PIPELINE), "init",
        "--source", str(drama_dir),
        "--output", str(out_parent),
        "--date", date,
        "--abbr", abbr,
        "--workers", str(workers),
    ]
    # 仅当语言明确可用时才显式传入 code；库外/冲突不传，交由 pipeline 自动标记待补译文。
    if lang_status in ("ok", "default_english") and code:
        cmd += ["--language", code]
    if no_tts:
        cmd += ["--no-tts"]
    rc, out, err = _run_subprocess(cmd)
    return {"drama": drama_dir.name, "rc": rc, "out": out, "err": err}


def cmd_init(args):
    dramas = discover_dramas(args.parent)
    manifest = load_manifest(args.parent, args.manifest)
    rows = manifest.get("dramas", [])
    # 语言以最新扫描为准（无 manifest 时现场检测）
    by_name = {r["drama"]: r for r in rows}
    tasks = []
    for d in dramas:
        row = by_name.get(d.name) or {"drama": d.name, "status": "unknown", "language": None}
        if row.get("status") == "unknown":
            lang = _detect_language(d)
            row = {"drama": d.name, "language": lang.get("code"), "locale": lang.get("locale"),
                   "status": lang.get("status"), "source": lang.get("source"), "reason": lang.get("reason")}
        tasks.append((d, row))

    results = []
    jobs = max(1, int(args.jobs))
    output_dir = getattr(args, "output", None)
    if jobs == 1:
        for d, row in tasks:
            results.append(_init_one(d, args.date, args.abbr, args.workers, args.no_tts, row, output_dir))
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(_init_one, d, args.date, args.abbr, args.workers, args.no_tts, row, output_dir): d
                       for d, row in tasks}
            for fut in as_completed(futures):
                results.append(fut.result())

    ok = 0
    for r in sorted(results, key=lambda x: x["drama"]):
        if r["rc"] == 0:
            ok += 1
            print(f"  ✅ {r['drama']}: init 成功")
        else:
            print(f"  ❌ {r['drama']}: init 失败")
            tail = (r["err"] or r["out"]).strip().splitlines()[-3:]
            for line in tail:
                print(f"       {line}")
    print(f"\n初始化完成: {ok}/{len(results)} 部成功")
    return results


# ── 运行 ──────────────────────────────────────────────────────────────────

def _read_state(drama_dir):
    state_path = Path(drama_dir) / "edit" / "pipeline_state.json"
    if not state_path.exists():
        return None
    try:
        with open(state_path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def _ranked_slots_path(state, edit_dir):
    """取 ranked_slots 的文件路径；内联 dict 则落盘到 edit 下。"""
    val = state.get("artifacts", {}).get("ranked_slots")
    if isinstance(val, str) and val:
        return val
    if isinstance(val, dict):
        out = Path(edit_dir) / "ranked_slots.json"
        with open(out, "w", encoding="utf-8") as f:
            json.dump(val, f, ensure_ascii=False, indent=2)
        return str(out)
    # 兜底：edit 目录下常见命名
    for cand in ("ranked_slots.json", "highlights.json"):
        p = Path(edit_dir) / cand
        if p.exists():
            return str(p)
    return None


def _plan_stages(state, edit_dir, requested_stages):
    """根据状态判断各阶段是否可执行，返回 [(stage, cmd, ready, reason)]。"""
    p = state.get("project", {})
    edit = Path(edit_dir)
    tracks = state.get("tracks", {})
    art = state.get("artifacts", {})

    final_dir = edit / "render" / "final"
    export_dir = p.get("export_dir")
    workers = p.get("workers", 8)

    plan = []
    for stage in requested_stages:
        if stage == "background":
            b_done = tracks.get("B_masters") == "done" and tracks.get("C_covers") in ("done", "pending", "skipped")
            cmd = [sys.executable, str(PIPELINE), "launch-background", "--edit", str(edit)]
            plan.append((stage, cmd, not b_done, "母版已完成" if b_done else "生成片尾母版"))
        elif stage == "render":
            clips = _ranked_slots_path(state, edit)
            if not clips or not Path(clips).exists():
                plan.append((stage, None, False, "缺少 ranked_slots.json（轨道A未完成）"))
            else:
                cmd = [sys.executable, str(PIPELINE), "render-batch", "--edit", str(edit),
                       "--clips", clips, "--workers", str(workers)]
                plan.append((stage, cmd, True, f"渲染 {Path(clips).name}"))
        elif stage == "freeze":
            render_dir = edit / "render"
            ready = render_dir.is_dir() and any(render_dir.glob("*.mp4"))
            cmd = [sys.executable, str(PIPELINE), "make-freeze-tails", "--edit", str(edit),
                   "--workers", str(workers)]
            plan.append((stage, cmd, ready, "已渲染高光" if ready else "缺少已渲染高光"))
        elif stage == "concat":
            freeze_dir = edit / "freeze_tails"
            cta = art.get("cta_master")
            ready = freeze_dir.is_dir() and bool(cta)
            cmd = [sys.executable, str(PIPELINE), "concat-final", "--edit", str(edit),
                   "--workers", str(max(2, workers // 2))]
            plan.append((stage, cmd, ready, "定格尾+CTA母版就绪" if ready else "缺少定格尾或CTA母版"))
        elif stage == "audit":
            ready = final_dir.is_dir() and any(final_dir.glob("*.mp4"))
            cmd = [sys.executable, str(PIPELINE), "audit", "--render-dir", str(final_dir), "--count", "200"]
            plan.append((stage, cmd, ready, "审计成片" if ready else "尚无成片"))
        elif stage == "deliver":
            ready = final_dir.is_dir() and any(final_dir.glob("*.mp4"))
            if not export_dir:
                plan.append((stage, None, False, "缺少导出目录"))
            else:
                cmd = [sys.executable, str(PIPELINE), "deliver", "--render-dir", str(final_dir),
                       "--export", str(export_dir)]
                plan.append((stage, cmd, ready, "复制到导出目录" if ready else "尚无成片"))
    return plan


def _run_drama(drama_dir, requested_stages, manifest_row):
    """单剧稳定串行执行各阶段；每阶段执行前动态重读状态。

    阶段间存在产物依赖（render→freeze→concat），若在循环前一次性静态评估 ready，
    会导致 render 完成前 freeze 被误判「缺少已渲染高光」而跳过。故改为逐阶段重读。
    """
    state = _read_state(drama_dir)
    if state is None:
        return {"drama": drama_dir.name, "status": "no_init", "stages": {}, "detail": "未初始化"}

    lang = manifest_row or {}
    if lang.get("status") in ("pending_translation", "conflict"):
        return {"drama": drama_dir.name, "status": "blocked_language", "stages": {},
                "detail": lang.get("reason") or "语种待补译文/冲突"}

    edit_dir = state.get("project", {}).get("edit_dir") or str(drama_dir / "edit")

    stage_results = {}
    for stage in requested_stages:
        # 逐阶段重读最新 state 与文件系统，确保依赖上一阶段产物的 ready 判断准确
        fresh = _read_state(drama_dir) or state
        plan = _plan_stages(fresh, edit_dir, [stage])
        if not plan:
            stage_results[stage] = {"status": "skipped", "reason": "未知阶段"}
            continue
        _, cmd, ready, reason = plan[0]
        if not ready:
            stage_results[stage] = {"status": "skipped", "reason": reason}
            continue
        rc, out, err = _run_subprocess(cmd)
        if rc == 0:
            stage_results[stage] = {"status": "ok", "reason": reason}
        else:
            detail = (err or out).strip().splitlines()[-3:]
            stage_results[stage] = {"status": "failed", "reason": reason, "detail": detail}
        state = fresh

    failed = [s for s, r in stage_results.items() if r.get("status") == "failed"]
    status = "failed" if failed else ("ok" if stage_results else "noop")
    return {"drama": drama_dir.name, "status": status, "stages": stage_results,
            "detail": f"{len(failed)} 阶段失败" if failed else ""}


def cmd_run(args):
    dramas = discover_dramas(args.parent)
    manifest = load_manifest(args.parent, args.manifest)
    rows = {r["drama"]: r for r in manifest.get("dramas", [])}

    requested = [s for s in args.stages.split(",") if s.strip()] if args.stages else list(STAGES)
    unknown = [s for s in requested if s not in STAGES]
    if unknown:
        print(f"❌ 未知阶段: {unknown}（可选: {','.join(STAGES)}）")
        sys.exit(1)

    jobs = max(1, int(args.jobs))
    tasks = [(d, requested, rows.get(d.name, {})) for d in dramas]

    results = []
    if jobs == 1:
        for d, req, row in tasks:
            results.append(_run_drama(d, req, row))
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(_run_drama, d, req, row): d for d, req, row in tasks}
            for fut in as_completed(futures):
                results.append(fut.result())

    # 汇总输出
    print("\n" + "=" * 78)
    print("  多剧批量运行汇总")
    print("=" * 78)
    for r in sorted(results, key=lambda x: x["drama"]):
        mark = {"ok": "✅", "blocked_language": "⛔", "failed": "❌", "no_init": "⬜", "noop": "◻️"}.get(r["status"], "❓")
        print(f"\n  {mark} {r['drama']}  [{r['status']}]")
        if r.get("detail"):
            print(f"       {r['detail']}")
        for stage, sr in r.get("stages", {}).items():
            s_mark = {"ok": "✅", "skipped": "⏭️", "failed": "❌"}.get(sr.get("status"), "❓")
            line = f"         {s_mark} {STAGE_LABELS.get(stage, stage)}"
            if sr.get("reason"):
                line += f"  — {sr['reason']}"
            print(line)
            for dline in sr.get("detail", []):
                print(f"            {dline}")
    return results


# ── 状态汇总 ──────────────────────────────────────────────────────────────

def _status_row(d):
    state = _read_state(d)
    if state is None:
        return {"drama": d.name, "status": "no_init", "language": None,
                "tracks": {}, "counts": {}, "reason": "未初始化"}
    p = state.get("project", {})
    cta = state.get("cta") or {}
    tracks = state.get("tracks", {})
    # 成片/封面数量
    final_dir = Path(p.get("edit_dir", d / "edit")) / "render" / "final"
    finals = len(list(final_dir.glob("*.mp4"))) if final_dir.is_dir() else 0
    covers = len(state.get("artifacts", {}).get("cover_videos") or [])
    return {
        "drama": d.name,
        "status": "init",
        "language": cta.get("language") or p.get("language"),
        "locale": cta.get("locale"),
        "voice_status": cta.get("voice_status"),
        "tracks": tracks,
        "counts": {"final": finals, "cover": covers},
        "reason": cta.get("pending_reason") or cta.get("voice_source_note"),
    }


def cmd_status(args):
    dramas = discover_dramas(args.parent)
    rows = [_status_row(d) for d in dramas]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return rows

    print("=" * 78)
    print("  多剧管道状态")
    print("=" * 78)
    for r in rows:
        if r["status"] == "no_init":
            print(f"  ⬜ {r['drama']}  — 未初始化")
            continue
        lang = r["language"] or "待补译文"
        voice = r.get("voice_status") or "-"
        tracks = r["tracks"]
        done = sum(1 for v in tracks.values() if v == "done")
        failed = sum(1 for v in tracks.values() if v == "failed")
        line = f"  {'✅' if failed == 0 else '❌'} {r['drama']}  |  {lang}"
        if r.get("locale"):
            line += f"/{r['locale']}"
        line += f"  |  voice={voice}  |  轨道 {done}/5 done"
        if failed:
            line += f", {failed} failed"
        line += f"  |  成片 {r['counts']['final']} 封面 {r['counts']['cover']}"
        print(line)
        if r.get("reason"):
            print(f"       ⚠️ {r['reason']}")
    print("=" * 78)
    return rows


# ── CLI ──────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="短剧广告多剧批量并行编排器 v2.3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="扫描父目录，自动分辨每部剧的语言")
    p_scan.add_argument("--parent", required=True, help="源父目录（含多部剧子目录）")
    p_scan.add_argument("--manifest", help="manifest JSON 路径（默认 <parent>/.batch_manifest.json）")

    p_init = sub.add_parser("init", help="批量初始化多部剧（按检测语言）")
    p_init.add_argument("--parent", required=True)
    p_init.add_argument("--output", help="导出父目录（每剧导出到 <output>/<剧名>-导出；缺省=源父目录）")
    p_init.add_argument("--manifest")
    p_init.add_argument("--date", required=True, help="交付日期 YYYY.MM.DD")
    p_init.add_argument("--abbr", default="SYY", help="人名缩写")
    p_init.add_argument("--workers", type=int, default=8)
    p_init.add_argument("--jobs", type=int, default=1, help="剧级并发数（稳定优先默认1）")
    p_init.add_argument("--no-tts", action="store_true", help="禁用自动TTS")

    p_run = sub.add_parser("run", help="按稳定顺序批量运行多部剧")
    p_run.add_argument("--parent", required=True)
    p_run.add_argument("--manifest")
    p_run.add_argument("--jobs", type=int, default=1, help="剧级并发数（稳定优先默认1）")
    p_run.add_argument("--stages", help="逗号分隔阶段，默认全部: background,render,freeze,concat,audit,deliver")

    p_status = sub.add_parser("status", help="多剧状态汇总")
    p_status.add_argument("--parent", required=True)
    p_status.add_argument("--json", action="store_true", help="输出 JSON")

    args = parser.parse_args()
    if not getattr(args, "command", None):
        parser.print_help()
        return

    if args.command == "scan":
        cmd_scan(args)
    elif args.command == "init":
        cmd_init(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "status":
        cmd_status(args)


if __name__ == "__main__":
    main()
