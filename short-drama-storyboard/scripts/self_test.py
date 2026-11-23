#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全包自检入口：逐个运行 scripts/ 下所有脚本的 --self-test 并汇总。

用法：
  python self_test.py          # 全量自检
  python self_test.py --list   # 仅列出将被自检的脚本
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SKIP = ("self_test.py",)          # 汇总脚本自身不进入子进程自检


def scripts():
    return sorted(f for f in os.listdir(HERE)
                  if f.endswith(".py") and f not in SKIP and f != "__init__.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    names = scripts()
    if a.list:
        for f in names:
            print("  " + f)
        print("合计 %d 个脚本" % len(names))
        return 0

    print("短剧分镜脚本技能 · 全包自检（%d 个脚本）" % len(names))
    ok = fail = 0
    failed = []
    for f in names:
        p = subprocess.run([sys.executable, os.path.join(HERE, f), "--self-test"],
                           capture_output=True, text=True, encoding="utf-8", errors="ignore")
        out = (p.stdout or "").strip().split("\n")
        tail = ""
        for line in reversed(out):
            if "self-test" in line and "通过" in line:
                tail = line.strip()
                break
        if p.returncode == 0:
            ok += 1
            print("  [PASS] %-34s %s" % (f, tail))
        else:
            fail += 1
            failed.append(f)
            print("  [FAIL] %-34s %s" % (f, tail or "退出码 %d" % p.returncode))
            for line in out[-8:]:
                if "[FAIL]" in line:
                    print("         " + line.strip())
    print("-" * 72)
    print("自检结果：%d/%d 脚本通过" % (ok, len(names)))
    if failed:
        print("未通过：%s" % "、".join(failed))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
