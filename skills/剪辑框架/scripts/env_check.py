# -*- coding: utf-8 -*-
"""剪映环境自检：草稿目录、剪映版本与 videoeditor.dll、pyJianYingDraft、加密能力。

特点：所有路径现场探测，不写死用户名/盘符/版本号，换机器直接能跑。

用法:
    python env_check.py            # 输出 JSON（供 AI 解析）
    python env_check.py --human    # 输出人话版（给用户看）
    python env_check.py --json     # 兼容旧用法，等同默认

退出码: 0 = 全部就绪；1 = 有阻塞项（详见 fixes）
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

IS_WIN = os.name == "nt"
DRAFT_SUBDIR = ["JianyingPro", "User Data", "Projects", "com.lveditor.draft"]
MAIN_FILES = ("draft_info.json", "draft_content.json")
PIP_CMD = '-m pip install -U "pyJianYingDraft>=0.3.0"'

# 在候选解释器里跑，回报它自己的能力
PROBE = r'''
import json, sys
info = {"python": sys.version.split()[0], "lib": None, "lib_version": "", "crypto": False, "error": None}
try:
    import pyJianYingDraft as d
    info["lib"] = getattr(d, "__file__", None)
    try:
        from importlib.metadata import version
        info["lib_version"] = version("pyJianYingDraft")
    except Exception:
        info["lib_version"] = getattr(d, "__version__", "") or ""
    from pyJianYingDraft.draft_crypto import encrypt_draft_file  # noqa: F401
    info["crypto"] = True
except Exception as e:
    info["error"] = "%s: %s" % (type(e).__name__, e)
print(json.dumps(info))
'''


def _uniq(seq):
    seen, out = set(), []
    for x in seq:
        if not x:
            continue
        k = os.path.normcase(os.path.abspath(x))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _drives():
    return "CDEFGHIJ" if IS_WIN else ""


def draft_root_candidates():
    """草稿目录候选：JY_DRAFT_ROOT > LOCALAPPDATA/APPDATA > C~J 盘。"""
    cands = []
    if os.environ.get("JY_DRAFT_ROOT"):
        cands.append(os.environ["JY_DRAFT_ROOT"])
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
        if base:
            cands.append(os.path.join(base, *DRAFT_SUBDIR))
    for d in _drives():
        cands.append(os.path.join(d + ":\\", *DRAFT_SUBDIR))
    return _uniq(cands)


def jy_roots():
    """剪映可能安装的位置：JY_APP_ROOT > %LOCALAPPDATA%\\JianyingPro、Program Files、C~J 盘。"""
    roots = []
    if os.environ.get("JY_APP_ROOT"):
        roots.append(os.environ["JY_APP_ROOT"])
    la = os.environ.get("LOCALAPPDATA")
    if la:
        roots.append(os.path.join(la, "JianyingPro", "Apps"))
        roots.append(os.path.join(la, "JianyingPro"))
    for env in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            roots.append(os.path.join(base, "JianyingPro"))
    for d in _drives():
        roots.append(os.path.join(d + ":\\", "JianyingPro"))
    return [r for r in _uniq(roots) if os.path.isdir(r)]


def _ver_key(name):
    nums = re.findall(r"\d+", name)
    return tuple(int(n) for n in nums) if nums else (0,)


def find_jy_install():
    """返回 (含 videoeditor.dll 的版本目录 或 None, 版本号 或 None)。

    优先认「目录名带版本号且含 videoeditor.dll」的目录；Apps 根目录下的启动器
    只作为兜底，并从它下面挑一个版本号目录。
    """
    hits = []
    for root in jy_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath[len(root):].count(os.sep) >= 3:
                dirnames[:] = []
            low = {f.lower() for f in filenames}
            has_dll = "videoeditor.dll" in low
            has_exe = "jianyingpro.exe" in low
            if not (has_dll or has_exe):
                continue
            base = os.path.basename(dirpath)
            ver = base if re.search(r"\d", base) else None
            hits.append((2 if has_dll else 1, ver or "", dirpath))
            if has_dll:
                dirnames[:] = []  # 版本目录已定位，不再下钻
    if not hits:
        return None, None
    hits.sort(key=lambda h: (h[0], _ver_key(h[1]), os.path.getmtime(h[2])), reverse=True)
    _, ver, best = hits[0]
    if not ver:  # 命中的是 Apps 根目录，从里面挑版本号最大的子目录
        try:
            subs = [d for d in os.listdir(best)
                    if os.path.isdir(os.path.join(best, d)) and re.search(r"\d", d)]
            if subs:
                ver = sorted(subs, key=_ver_key, reverse=True)[0]
                best = os.path.join(best, ver)
        except Exception:
            pass
    return best, (ver or None)


def python_candidates():
    """可用的解释器候选：WORKBUDDY_PYTHON > 当前解释器 > WorkBuddy 各环境 > PATH。"""
    cands = []
    if os.environ.get("WORKBUDDY_PYTHON"):
        cands.append(os.environ["WORKBUDDY_PYTHON"])
    cands.append(sys.executable)
    home = os.path.expanduser("~")
    for pat in (
        os.path.join(home, ".workbuddy", "binaries", "python", "envs", "*", "Scripts", "python.exe"),
        os.path.join(home, ".workbuddy", "binaries", "python", "envs", "*", "bin", "python3*"),
        os.path.join(home, ".workbuddy", "binaries", "python", "*", "python.exe"),
        os.path.join(home, "AppData", "Local", "Programs", "Python", "Python3*", "python.exe"),
    ):
        cands.extend(sorted(glob.glob(pat)))
    for name in ("python", "python3", "py"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    return _uniq([c for c in cands if c and os.path.isfile(c)])


def probe_python(exe):
    try:
        r = subprocess.run([exe, "-c", PROBE], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}
    if r.returncode != 0:
        return {"error": (r.stderr or "").strip()[-300:] or "该解释器无法运行"}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"error": "探测输出无法解析"}


def best_python():
    """挑一个能导入库、最好还带加密模块的解释器；返回 (info, 全部尝试记录)。"""
    tried, best_lib = [], None
    for exe in python_candidates():
        info = probe_python(exe)
        info["path"] = exe
        tried.append(info)
        if info.get("lib") and info.get("crypto"):
            return info, tried
        if info.get("lib") and not best_lib:
            best_lib = info
    if best_lib:
        return best_lib, tried
    ran = [t for t in tried if not t.get("error")]
    return (ran[0] if ran else (tried[0] if tried else None)), tried


def detect_encrypted_era(draft_root):
    """读最近 15 个草稿主文件：任一为密文即可认为处于加密时代。"""
    files = []
    for name in MAIN_FILES:
        files.extend(glob.glob(os.path.join(draft_root, "*", name)))
    files.sort(key=os.path.getmtime, reverse=True)
    for f in files[:15]:
        try:
            with open(f, "rb") as fh:
                if fh.read(1) != b"{":
                    return True, f
        except Exception:
            continue
    return (False if files else None), (files[0] if files else None)


def main():
    human = "--human" in sys.argv
    report = {"ok": True, "items": [], "fixes": []}

    def add(name, ok, detail=""):
        report["items"].append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            report["ok"] = False

    # 1. 解释器与依赖
    py, tried = best_python()
    py = py or {}
    has_lib = bool(py.get("lib"))
    has_crypto = bool(py.get("crypto"))
    add("Python 解释器", bool(has_lib), "%s（Python %s）" % (py.get("path"), py.get("python"))
        if has_lib else "在 %d 个候选解释器里都没找到装好 pyJianYingDraft 的那个" % len(tried))
    add("pyJianYingDraft", has_lib,
        ("可导入 v%s，位于 %s" % (py.get("lib_version") or "?", py.get("lib")))
        if has_lib else "未安装（需 aoguai 分支，官方原版不支持剪映 6+ 加密）")
    add("草稿加密模块", has_crypto,
        "draft_crypto 可用（aoguai 分支）" if has_crypto else "缺少 draft_crypto，无法生成剪映 6+ 能读的草稿")

    if not (has_lib and has_crypto):
        exe = py.get("path") or sys.executable
        report["fixes"].append('"%s" %s' % (exe, PIP_CMD))

    # 2. 草稿目录
    draft_root = None
    for cand in draft_root_candidates():
        if os.path.isdir(cand):
            draft_root = cand
            break
    if draft_root:
        n = len([d for d in os.listdir(draft_root) if os.path.isdir(os.path.join(draft_root, d))])
        add("草稿目录", True, "%s（%d 个草稿）" % (draft_root, n))
    else:
        add("草稿目录", False, "未找到剪映草稿目录：可能没装剪映，或装了但从没打开过")
        report["fixes"].append("打开一次剪映专业版（能看到首页即可）后重跑自检；"
                               "草稿在别的盘时设 JY_DRAFT_ROOT 指向 ...\\com.lveditor.draft")

    # 3. 剪映程序
    jy_dir, jy_ver = find_jy_install()
    add("剪映程序", bool(jy_dir),
        "版本 %s，目录 %s" % (jy_ver or "未知", jy_dir) if jy_dir
        else "未找到含 videoeditor.dll 的剪映版本目录")
    if not jy_dir:
        report["fixes"].append("安装剪映专业版 6.0 及以上并打开一次；装在 D 盘等非系统盘无需配置，"
                               "自定义安装路径可设 JY_APP_ROOT 指向剪映根目录（含版本号子目录的那一层）")

    # 3b. 高版本加密校验兼容（11.7+ 的 dll 解密 ABI 变化，库自带往返校验必误报）
    if jy_dir and jy_ver:
        m = re.match(r"(\d+)\.(\d+)", jy_ver)
        if m and (int(m.group(1)), int(m.group(2))) >= (11, 7):
            add("加密校验兼容", True,
                "剪映 %s ≥ 11.7：库自带往返校验会误报 decrypt failed，"
                "框架已自动跳过（密文本身正常，用剪映实际打开验证）" % jy_ver)
            report["need_no_roundtrip"] = True
        else:
            report["need_no_roundtrip"] = False

    # 4. 加密判定
    encrypted, sample = detect_encrypted_era(draft_root) if draft_root else (None, None)
    report["encrypted_era"] = bool(encrypted)
    report["sample_draft_file"] = sample
    if encrypted is None:
        add("草稿加密", bool(jy_dir), "无历史草稿，按剪映版本号判断（≥6 即加密）；版本也读不到时用 --encrypt 强制")
    elif encrypted:
        add("草稿加密", bool(jy_dir and has_crypto), "本机剪映生成密文草稿，输出草稿将自动加密")
    else:
        add("草稿加密", True, "本机草稿为明文，无需加密")

    report["draft_root"] = draft_root
    report["jy_install_dir"] = jy_dir
    report["jy_version"] = jy_ver
    report["python"] = {
        "path": py.get("path"),
        "version": py.get("python"),
        "lib_version": py.get("lib_version"),
        "crypto": has_crypto,
        "tried": len(tried),
    }

    if human:
        print("剪映环境自检")
        for it in report["items"]:
            print("  [%s] %s：%s" % ("OK" if it["ok"] else "!!", it["name"], it["detail"]))
        if report["python"].get("path"):
            print("\n后续命令请用这个解释器：\n  %s" % report["python"]["path"])
        if report["fixes"]:
            print("\n要修的地方：")
            for i, f in enumerate(report["fixes"], 1):
                print("  %d. %s" % (i, f))
        print("\n结论：%s" % ("环境就绪，可以生成草稿" if report["ok"] else "有阻塞项，按上面修完再跑"))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
