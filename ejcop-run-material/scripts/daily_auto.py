#!/usr/bin/env python3
"""
daily_auto.py -- 每日一条龙：建当天目录 -> 拉消耗素材 -> 导出下载数据 CSV -> 裂变 -> 归并 -> 分 国内/国外

目录约定（用户 2026-12-16 定）:
  <base>/<YYMMDD>/裂变/下载素材/   <- 网站下载的素材（按峰值日 12.14/ 子目录存）
  <base>/<YYMMDD>/裂变/下载素材/下载视频数据_<YYMMDD>.csv  <- 下载素材数据表（2026-12-17 定，自动出）
  <base>/<YYMMDD>/裂变/裂变导出/   <- 裂变后的成片（剧名/国内|国外/…）

下载口径（沿用 2026-12-15 的滚动规则）:
  前 N 天（默认 2 天）消耗 >= 100；当天消耗 >= 50
  （例: 261216 → 12.14~12.15 阈值100 + 12.16 阈值50）

用法:
  python daily_auto.py                 # 跑今天
  python daily_auto.py --date 261216
  python daily_auto.py --skip-download # 只跑裂变（素材已下好）
  python daily_auto.py --count 5 --jobs 4 --prev-days 2 --prev-threshold 100 --today-threshold 50
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # .../ejcop-run-material/scripts
SKILLS = HERE.parents[1]                        # ~/.workbuddy/skills
RUN_MATERIAL = HERE / "run_material.py"
EXPORT_REPORT = HERE / "export_download_report.py"
FISSION_SCRIPTS = SKILLS / "video-fission-derivative" / "scripts"
PIPELINE = FISSION_SCRIPTS / "pipeline.py"
DEFAULT_STATE = r"C:/Users/HP/WorkBuddy/spaces/2026_11_27_14-39-00/ejcop_state_live.json"
DEFAULT_BASE = r"C:/苏月圆/0海外/WorkBuddy视频复刻"
NO_PROXY_ENV = {**os.environ, "NO_PROXY": "*", "no_proxy": "*", "HTTP_PROXY": "", "HTTPS_PROXY": "",
                "http_proxy": "", "https_proxy": ""}


def _parse_date(s: str | None) -> _dt.date:
    if not s:
        return _dt.date.today()
    s = s.strip()
    if len(s) == 6 and s.isdigit():           # YYMMDD
        return _dt.date(2000 + int(s[:2]), int(s[2:4]), int(s[4:6]))
    return _dt.date.fromisoformat(s)          # YYYY-MM-DD


def run(cmd: list[str], label: str) -> int:
    print(f"\n[{label}] " + " ".join(str(c) for c in cmd[:4]) + " ...", flush=True)
    cp = subprocess.run([str(c) for c in cmd], env=NO_PROXY_ENV)
    if cp.returncode != 0:
        print(f"[失败] {label} 退出码 {cp.returncode}", file=sys.stderr)
    return cp.returncode



PW_PY_CANDIDATES = [
    r"C:/Users/HP/.workbuddy/binaries/python/envs/default/Scripts/python.exe",
]


def ensure_token(state: Path) -> bool:
    """启动前探活登录态；401 时用带 playwright 的解释器跑 refresh_token.py 自动续期。"""
    import json
    import urllib.request
    import urllib.parse
    try:
        st = json.loads(state.read_text(encoding="utf-8"))
        tok = next(c["value"] for c in st["cookies"] if c["name"] == "International-Admin-Token")
    except Exception as exc:  # noqa: BLE001
        print(f"[警告] 读取登录态失败: {exc}", file=sys.stderr)
        return False

    def probe(t: str) -> bool:
        day = _dt.date.today().isoformat()
        u = ("https://adinte.ejcop.com/prod-api/ad/tiktok/report/material-metric/summary?"
             + urllib.parse.urlencode({"startDate": day, "endDate": day}))
        r = urllib.request.Request(u, headers={"Authorization": "Bearer " + t,
                                               "International-Admin-Token": t,
                                               "Accept": "application/json",
                                               "User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                return json.loads(f.read().decode()).get("code") == 200
        except Exception:  # noqa: BLE001
            return False

    if probe(tok):
        return True
    print("[登录态过期] 尝试自动续期 ...")
    refresh = HERE / "refresh_token.py"
    for py in PW_PY_CANDIDATES + [sys.executable]:
        if not Path(py).exists():
            continue
        cp = subprocess.run([py, str(refresh), "--state", str(state)],
                            capture_output=True, text=True, env=NO_PROXY_ENV)
        if cp.returncode == 0:
            try:
                st = json.loads(state.read_text(encoding="utf-8"))
                tok = next(c["value"] for c in st["cookies"] if c["name"] == "International-Admin-Token")
                if probe(tok):
                    print("[登录态] 自动续期成功")
                    return True
            except Exception:  # noqa: BLE001
                pass
    print("[错误] 登录态仍无效，需要手动登录（relogin_wait.py）", file=sys.stderr)
    return False

def download_window(start: _dt.date, end: _dt.date, threshold: float,
                    out_dir: Path, state: Path) -> int:
    manifest = out_dir / f"manifest_{start:%m%d}_{end:%m%d}.json"
    cmd = [sys.executable, str(RUN_MATERIAL),
           "--start", start.isoformat(), "--end", end.isoformat(),
           "--out", str(out_dir), "--threshold", str(threshold),
           "--state", str(state), "--dedupe-apply",
           "--manifest", str(manifest)]
    return run(cmd, f"下载 {start}~{end} 消耗>={threshold:g} ({manifest.name})")


def build_staging(dl_dir: Path, staging: Path) -> int:
    """把 下载素材/<日期>/*.mp4 硬链接到中转目录（平铺），返回条数。"""
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    n = 0
    seen: dict[str, Path] = {}
    for p in sorted(dl_dir.rglob("*.mp4")):
        if p.parent == dl_dir or p.is_file():
            if p.name in seen:      # 同名只放一次（去重兜底）
                continue
            seen[p.name] = p
            t = staging / p.name
            try:
                os.link(p, t)
            except OSError:
                shutil.copy2(p, t)
            n += 1
    return n


def count_mp4(root: Path) -> int:
    return sum(1 for _ in root.rglob("*.mp4")) if root.exists() else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="每日自动化：建目录 -> 下载 -> 裂变 -> 归并")
    ap.add_argument("--date", default=None, help="日期 YYMMDD 或 YYYY-MM-DD，默认今天")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--state", default=DEFAULT_STATE)
    ap.add_argument("--prev-days", type=int, default=2, help="前 N 天用高阈值（默认2）")
    ap.add_argument("--prev-threshold", type=float, default=100.0)
    ap.add_argument("--today-threshold", type=float, default=50.0)
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--skip-download", action="store_true", help="跳过下载，直接裂变已有素材")
    ap.add_argument("--skip-fission", action="store_true", help="只下载不裂变")
    ap.add_argument("--skip-report", action="store_true", help="跳过下载数据 CSV 导出（默认会导出到 下载素材/下载视频数据_<YYMMDD>.csv）")
    args = ap.parse_args()

    d = _parse_date(args.date)
    tag = f"{d:%y%m%d}"
    root = Path(args.base) / tag
    dl_dir = root / "裂变" / "下载素材"
    out_dir = root / "裂变" / "裂变导出"
    staging = root / "_待裂变"
    dl_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    state = Path(args.state)

    print(f"== 日期 {d} (tag {tag}) ==")
    print(f"  下载素材: {dl_dir}")
    print(f"  裂变导出: {out_dir}")
    print(f"  下载口径: 前 {args.prev_days} 天 >={args.prev_threshold:g}，当天 >={args.today_threshold:g}")

    if not args.skip_download:
        if not ensure_token(state):
            return 3
        if args.prev_days > 0:
            s = d - _dt.timedelta(days=args.prev_days)
            e = d - _dt.timedelta(days=1)
            rc = download_window(s, e, args.prev_threshold, dl_dir, state)
            if rc != 0:
                print(f"[警告] 窗口 {s}~{e} 有下载失败(退出码 {rc})，已下到的照常继续", file=sys.stderr)
        rc = download_window(d, d, args.today_threshold, dl_dir, state)
        if rc != 0:
            print(f"[警告] 当天窗口有下载失败(退出码 {rc})，已下到的照常继续", file=sys.stderr)

    total_dl = count_mp4(dl_dir)
    print(f"\n[下载素材] {total_dl} 条")

    if not args.skip_report:
        run([sys.executable, str(EXPORT_REPORT), str(dl_dir)], "导出下载数据 CSV")

    if args.skip_fission:
        print("跳过裂变（--skip-fission）")
        return 0
    if total_dl == 0:
        print("[跳过裂变] 没有下载到素材")
        return 0

    n_stage = build_staging(dl_dir, staging)
    print(f"[中转] 硬链接 {n_stage} 条 -> {staging}")

    cmd = [sys.executable, str(PIPELINE), str(staging), "-o", str(out_dir),
           "-n", str(args.count), "--date-tag", tag,
           "--variant-tag", "视频裂变衍生-SYY", "--jobs", str(args.jobs),
           "--skip-existing", "--unify"]
    rc = run(cmd, "裂变 + 归并 + 分国内国外")
    if rc != 0:
        print("[警告] 裂变流程返回非 0，保留 _待裂变 便于续跑", file=sys.stderr)
        return rc

    shutil.rmtree(staging, ignore_errors=True)
    n_out = count_mp4(out_dir)
    n_dramas = sum(1 for p in out_dir.iterdir() if p.is_dir()) if out_dir.exists() else 0
    print(f"\n== 完成 ==\n  下载素材: {total_dl} 条\n  裂变导出: {n_out} 条 / {n_dramas} 个剧文件夹")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
