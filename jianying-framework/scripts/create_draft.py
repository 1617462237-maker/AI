# -*- coding: utf-8 -*-
"""根据 JSON spec 生成剪映草稿，自动检测并应用草稿加密。

spec 字段（均可省略）:
  name/width/height/fps     草稿名与画布（默认 1920x1080/30fps）
  video[]  {src, start, dur, volume, speed, transition, track}
  audio[]  {src, start, dur, volume, speed, fade_in, fade_out, track}
  text[]   {text, start, dur, font_size, color, track}
  srt      {path, offset, track}   导入字幕文件
时间支持 "1.5s"/"0.5m" 字符串或秒数(float)；建议一律写 "X.Xs" 字符串。
track 选填：给出时片段加入该名称的轨道（多条同类轨道时必须给）。

跨机器：剪映安装目录与草稿目录均为现场探测（%LOCALAPPDATA% / Program Files / C~J 盘），
可用 --draft-dir 或环境变量 JY_DRAFT_ROOT 覆盖草稿目录。
"""
import argparse
import glob
import json
import os
import re
import sys

MAIN_FILES = ("draft_info.json", "draft_content.json")
DRAFT_SUBDIR = ["JianyingPro", "User Data", "Projects", "com.lveditor.draft"]


def _drives():
    return "CDEFGHIJ" if os.name == "nt" else ""


def find_draft_root():
    """草稿目录：JY_DRAFT_ROOT > LOCALAPPDATA/APPDATA > C~J 盘。"""
    cands = []
    if os.environ.get("JY_DRAFT_ROOT"):
        cands.append(os.environ["JY_DRAFT_ROOT"])
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
        if base:
            cands.append(os.path.join(base, *DRAFT_SUBDIR))
    for d in _drives():
        cands.append(os.path.join(d + ":\\", *DRAFT_SUBDIR))
    for c in cands:
        if os.path.isdir(c):
            return c
    return cands[0] if cands else os.path.join("", *DRAFT_SUBDIR)


try:
    import pyJianYingDraft as draft
    from pyJianYingDraft import (AudioSegment, TextSegment, TextStyle, TrackSpec,
                                 TrackType, VideoSegment, trange)
except ImportError as e:  # 给出可执行的修复提示，而不是裸 traceback
    print(json.dumps({
        "ok": False,
        "error": "缺少 pyJianYingDraft（需 aoguai 分支，支持剪映 6+ 加密）",
        "detail": str(e),
        "fix": '先运行 scripts/env_check.py 拿到可用解释器，再执行：'
               '-m pip install -U "pyJianYingDraft>=0.3.0"',
    }, ensure_ascii=False))
    sys.exit(1)


def _ver_key(name):
    nums = re.findall(r"\d+", name)
    return tuple(int(n) for n in nums) if nums else (0,)


def find_jy_dir():
    """返回含 videoeditor.dll 的剪映版本目录（JY_APP_ROOT > %LOCALAPPDATA% > Program Files > C~J 盘）。"""
    roots = []
    if os.environ.get("JY_APP_ROOT"):
        roots.append(os.environ["JY_APP_ROOT"])
    la = os.environ.get("LOCALAPPDATA")
    if la:
        roots.append(os.path.join(la, "JianyingPro"))
    for env in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            roots.append(os.path.join(base, "JianyingPro"))
    for d in _drives():
        roots.append(os.path.join(d + ":\\", "JianyingPro"))

    cands = []
    for root in [r for r in roots if os.path.isdir(r)]:
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath[len(root):].count(os.sep) >= 3:
                dirnames[:] = []
            if "videoeditor.dll" in {f.lower() for f in filenames}:
                cands.append((_ver_key(os.path.basename(dirpath)),
                              os.path.getmtime(dirpath), dirpath))
                dirnames[:] = []
    if not cands:
        return None
    cands.sort(reverse=True)
    return cands[0][2]


def need_encrypt(draft_root):
    """判断本机剪映是否处于加密草稿时代。必须在生成新草稿【之前】调用。

    顺序：① 剪映版本号主版本 >= 6 → 需要加密（最稳，不受历史草稿干扰）
          ② 版本号读不出时，看最近 15 个历史草稿，任一为密文即算加密时代
    剪映 6+ 的主文件是 draft_info.json，旧版是 draft_content.json，两者都要看。
    """
    jy = find_jy_dir() or ""
    m = re.search(r"(\d+)\.\d+", os.path.basename(jy))
    if m:
        return int(m.group(1)) >= 6
    if not os.path.isdir(draft_root):
        return False
    files = []
    for fn in MAIN_FILES:
        files.extend(glob.glob(os.path.join(draft_root, "*", fn)))
    files.sort(key=os.path.getmtime, reverse=True)
    for p in files[:15]:
        try:
            with open(p, "rb") as f:
                if f.read(1) != b"{":
                    return True
        except Exception:
            continue
    return False


def roundtrip_supported(jy_dir):
    """剪映 11.7+ 的 dll 解密 ABI 变化，库自带的解密往返校验必误报。

    返回 False 表示应当跳过往返校验（密文本身仍是好的，用剪映实际打开验证）。
    """
    m = re.search(r"(\d+)\.(\d+)", os.path.basename(jy_dir or ""))
    if not m:
        return True
    return (int(m.group(1)), int(m.group(2))) < (11, 7)


def encrypt_draft(draft_path, validate_roundtrip=None):
    """加密草稿主文件。剪映 6+ 主文件为 draft_info.json，同时兼容处理旧 draft_content.json。

    validate_roundtrip=None 时按剪映版本自动判定：<11.7 校验，>=11.7 跳过（避免 ABI 误报）。
    """
    import time
    from pyJianYingDraft.draft_crypto import encrypt_draft_file
    jy = find_jy_dir()
    if not jy:
        raise RuntimeError("需要加密但找不到含 videoeditor.dll 的剪映目录：请先安装/打开一次剪映，"
                           "或运行 scripts/env_check.py 查看诊断")
    if validate_roundtrip is None:
        validate_roundtrip = roundtrip_supported(jy)
    targets = [os.path.join(draft_path, fn) for fn in MAIN_FILES]
    # 等待文件落盘（偶发写入时序问题）
    for _ in range(10):
        if any(os.path.isfile(t) for t in targets):
            break
        time.sleep(0.3)
    done = []
    for t in targets:
        if os.path.isfile(t):
            # isolated=True 在子进程调 DLL，避免 ABI 崩溃波及本进程
            encrypt_draft_file(t, output_path=t, jy_install_dir=jy,
                               validate_roundtrip=validate_roundtrip, isolated=True)
            done.append(os.path.basename(t))
    return done


def build(spec, draft_root):
    name = spec.get("name", "WorkBuddy草稿")
    folder = draft.DraftFolder(draft_root)
    script = folder.create_draft(name, spec.get("width", 1920), spec.get("height", 1080),
                                 fps=spec.get("fps", 30), allow_replace=True)
    draft_path = os.path.join(draft_root, name)
    made_tracks = set()

    def ensure_track(ttype, track_name, default_when_empty=True):
        """按需建立轨道；同名同类只建一次。"""
        key = (ttype, track_name)
        if key in made_tracks:
            return
        if track_name:
            script.append_track(TrackSpec(ttype, name=track_name))
        elif default_when_empty:
            script.append_track(TrackSpec(ttype))
        made_tracks.add(key)

    def place(segment, ttype, track_name):
        if track_name:
            script.add_segment(segment, track=track_name)
        else:
            script.add_segment(segment)

    video_spec = spec.get("video") or []
    for i, seg in enumerate(video_spec):
        ensure_track(TrackType.video, seg.get("track"))
        vs = VideoSegment(seg["src"], trange(seg["start"], seg["dur"]),
                          volume=seg.get("volume", 1.0), speed=seg.get("speed"))
        if seg.get("transition") and i > 0:
            try:
                tt = draft.TransitionType[seg["transition"]]
            except KeyError:
                print(f"[warn] 转场 {seg['transition']} 不存在，已跳过", file=sys.stderr)
            else:
                vs.add_transition(tt)
        place(vs, TrackType.video, seg.get("track"))

    audio_spec = spec.get("audio") or []
    for seg in audio_spec:
        ensure_track(TrackType.audio, seg.get("track"))
        asg = AudioSegment(seg["src"], trange(seg["start"], seg["dur"]),
                           volume=seg.get("volume", 1.0), speed=seg.get("speed"))
        if seg.get("fade_in") or seg.get("fade_out"):
            asg.add_fade(seg.get("fade_in", "0s"), seg.get("fade_out", "0s"))
        place(asg, TrackType.audio, seg.get("track"))

    text_spec = spec.get("text") or []
    for seg in text_spec:
        ensure_track(TrackType.text, seg.get("track"))
        style_kwargs = {"size": seg.get("font_size", 8)}
        if seg.get("color"):
            style_kwargs["color"] = tuple(seg["color"])
        ts = TextSegment(seg["text"], trange(seg["start"], seg["dur"]),
                         style=TextStyle(**style_kwargs))
        place(ts, TrackType.text, seg.get("track"))

    srt = spec.get("srt")
    if srt and srt.get("path"):
        srt_track = srt.get("track") or "字幕"
        ensure_track(TrackType.text, srt_track, default_when_empty=not text_spec)
        script.import_srt(srt["path"], srt_track, time_offset=srt.get("offset", 0))

    script.save()
    return name, draft_path


def main():
    ap = argparse.ArgumentParser(description="根据 JSON spec 生成剪映草稿")
    ap.add_argument("--spec", required=True, help="JSON spec 文件路径")
    ap.add_argument("--draft-dir", default=None,
                    help="草稿根目录（默认自动探测剪映草稿目录）")
    ap.add_argument("--encrypt", action="store_true", help="强制加密（草稿目录为空、无历史草稿可判断时用）")
    ap.add_argument("--no-encrypt", action="store_true", help="强制不加密")
    ap.add_argument("--no-roundtrip", action="store_true",
                    help="强制跳过加密后的解密往返校验（默认已按剪映版本自动判定：>=11.7 自动跳过）")
    args = ap.parse_args()

    draft_root = args.draft_dir or find_draft_root()
    if not os.path.isdir(draft_root):
        print(json.dumps({
            "ok": False,
            "error": f"草稿目录不存在: {draft_root}；请先安装并打开一次剪映",
            "fix": "草稿在别的盘时用 --draft-dir 指定，或设环境变量 JY_DRAFT_ROOT",
        }, ensure_ascii=False))
        sys.exit(1)

    try:
        with open(args.spec, encoding="utf-8") as f:
            spec = json.load(f)
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"spec 读取失败: {e}"}, ensure_ascii=False))
        sys.exit(1)

    for seg in (spec.get("video") or []) + (spec.get("audio") or []):
        if not os.path.isfile(seg.get("src", "")):
            print(json.dumps({"ok": False, "error": f"素材不存在: {seg.get('src')}"},
                             ensure_ascii=False))
            sys.exit(1)

    # 必须在 build 之前判定：生成之后再读，会读到刚写出的明文草稿，误判成明文时代
    do_encrypt = not args.no_encrypt and (args.encrypt or need_encrypt(draft_root))
    name, draft_path = build(spec, draft_root)

    encrypted = False
    if do_encrypt:
        vr = False if args.no_roundtrip else None  # None = 按版本自动判定
        encrypt_draft(draft_path, validate_roundtrip=vr)
        encrypted = True

    print(json.dumps({"ok": True, "draft_name": name, "draft_path": draft_path,
                      "encrypted": encrypted,
                      "hint": "若剪映已打开，进入任意草稿再退出即可刷新草稿列表"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
