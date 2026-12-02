# -*- coding: utf-8 -*-
"""TikTok 清理任务实时进度面板 HTTP 服务（v11，2026-12-03）。

与 batch_clean_groups.py 解耦的常驻服务：服务 reports 目录，浏览器打开
    http://127.0.0.1:8765/progress.html
即可实时看到各账号清理进度（页面每 2s 轮询 progress.json 自动刷新）。

清理任务启动前先起本服务；任务跑完后服务仍在（面板显示「任务已结束」），
需要时可 Ctrl+C 手动关闭。

用法：
    python progress_server.py [reports目录] [端口]
    默认：reports目录 = ../tiktok-cleaner/reports（core.DEFAULT_REPORTS_DIR），端口 8765
"""
import argparse
import functools
import http.server
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report_dir", nargs="?", default=None, help="reports 目录（默认 tiktok-cleaner/reports）")
    ap.add_argument("port", type=int, nargs="?", default=8765, help="监听端口（默认 8765）")
    args = ap.parse_args()

    if args.report_dir:
        report_dir = Path(args.report_dir)
    else:
        try:
            import tiktok_browser_cleaner as core
            report_dir = Path(core.DEFAULT_REPORTS_DIR)
        except Exception:
            report_dir = Path("reports")
    report_dir.mkdir(parents=True, exist_ok=True)

    # 禁用 JSON 缓存，保证面板每次轮询都拿到最新进度
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(report_dir))
    handler.log_message = lambda *a, **k: None  # 静默访问日志

    # 长驻服务，任务结束后不自动退出（用户手动 Ctrl+C）
    class _Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

    srv = _Server(("127.0.0.1", args.port), handler)
    print(f"进度面板服务已启动: http://127.0.0.1:{args.port}/progress.html")
    print(f"服务目录: {report_dir}")
    print("（清理任务结束后本服务保持运行，Ctrl+C 手动关闭）", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已关闭进度面板服务")


if __name__ == "__main__":
    main()
