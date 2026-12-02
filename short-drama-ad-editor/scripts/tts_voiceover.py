#!/usr/bin/env python3
"""v2.2.2 ElevenLabs 多语言 CTA 口播自动生成（男/女双声线 + 缓存）。

职责单一：把 CTA 文案合成目标语言口播，返回 (mp3路径, 时长)。
- 声线：Liam(男) / Laura(女)，模型 eleven_v3，voice_settings stability=0.5 / speed=1.12。
- 某语言主声线不支持 → 按 FALLBACK_VOICES 回退多语言声线，仍输出目标语言。
- 全部失败 → 返回 (None, 原因)，由编排器标记待处理，绝不降级英语。
- 缓存：按 locale + gender + 文案 + 模型 + 声线 隔离，命中即复用。
"""
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
import urllib.error
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
SKILL_ROOT = SCRIPT_DIR.parent

API_URL = "https://api.elevenlabs.io/v1/text-to-speech"

_ENV_CANDIDATES = [
    Path(SKILL_ROOT) / ".env",                                     # 本 skill 根目录
    Path(os.path.expanduser("~/.workbuddy/skills/video-use/.env")),  # 已确认存在的共享 .env
]


def load_api_key(key_arg=None):
    """读取 ElevenLabs API key：显式参数 > 环境变量 > .env 文件。不落盘、不写进状态。"""
    if key_arg:
        return key_arg
    if os.environ.get("ELEVENLABS_API_KEY"):
        return os.environ["ELEVENLABS_API_KEY"]
    for env_file in _ENV_CANDIDATES:
        try:
            if not env_file.is_file():
                continue
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                if key.strip() == "ELEVENLABS_API_KEY" and value.strip():
                    return value.strip().strip('"').strip("'")
        except OSError:
            continue
    return None


def _probe_duration(path):
    """探测音频时长（秒）；失败返回 None。"""
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        p = subprocess.run([ffprobe, "-v", "error", "-of", "json", "-show_format", str(path)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if p.returncode != 0:
            return None
        data = json.loads(p.stdout)
        return float(data.get("format", {}).get("duration", 0))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        return None


def synthesize(text, voice_id, output_path, api_key=None,
               model_id="eleven_v3", voice_settings=None, output_format="mp3_44100_128"):
    """调用 ElevenLabs 合成单条口播，写入 output_path。失败抛 RuntimeError(含服务器原因)。"""
    if not api_key:
        raise RuntimeError("缺少 ElevenLabs API key")
    if not voice_id:
        raise RuntimeError("缺少 voice_id")
    payload = {
        "text": text,
        "model_id": model_id,
        "voice_settings": voice_settings or {"stability": 0.5, "speed": 1.12},
    }
    req = urllib.request.Request(
        f"{API_URL}/{voice_id}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            audio = resp.read()
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except OSError:
            pass
        raise RuntimeError(f"ElevenLabs HTTP {exc.code}: {body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"ElevenLabs 网络错误: {exc.reason}") from exc

    if not audio:
        raise RuntimeError("ElevenLabs 返回空音频")
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(audio)
    return output_path


def _cache_key(locale, gender, text, model_id, voice_id):
    raw = json.dumps({"locale": locale, "gender": gender, "text": text,
                      "model_id": model_id, "voice_id": voice_id},
                     ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ensure_voiceover(cta, gender, cache_dir, api_key=None, voices=None, fallback_voices=None,
                     model_id=None, voice_settings=None, output_format=None):
    """为 cta 的指定 gender 生成/复用口播，返回 (mp3路径, 时长) 或 (None, 原因)。

    缓存路径：<cache_dir>/<locale>/<gender>/<sha256>.mp4→.mp3
    顺序：主声线 → 兜底多语言声线（仍目标语言）→ 全失败返回 None（不降级英语）。
    """
    from cta_localization import VOICES, FALLBACK_VOICES as _FB, TTS_DEFAULTS

    voices = voices or VOICES
    fallback_voices = fallback_voices or _FB
    model_id = model_id or TTS_DEFAULTS["model_id"]
    voice_settings = voice_settings or TTS_DEFAULTS["voice_settings"]
    output_format = output_format or TTS_DEFAULTS["output_format"]

    text = cta.get("tts", {}).get(gender, {}).get("text") or cta.get("excited_text")
    locale = cta.get("locale") or cta.get("language") or "en-US"
    if not text:
        return None, f"缺少{gender}口播文案（待补译文）"

    primary = voices.get(gender) or {}
    candidates = []
    if primary.get("id"):
        candidates.append(primary)
    candidates.extend(fallback_voices.get(gender, []))

    if not api_key:
        api_key = load_api_key()
    if not api_key:
        return None, "缺少 ElevenLabs API key（设置环境变量 ELEVENLABS_API_KEY 或 skill 根目录 .env）"

    cache_dir = Path(cache_dir)
    last_err = None
    for voice in candidates:
        key = _cache_key(locale, gender, text, model_id, voice["id"])
        out_file = cache_dir / locale / gender / f"{key}.mp3"
        if out_file.is_file() and out_file.stat().st_size > 0:
            duration = _probe_duration(out_file)
            if duration and duration > 0:
                return str(out_file), duration
        try:
            synthesize(text, voice["id"], out_file, api_key=api_key,
                       model_id=model_id, voice_settings=voice_settings,
                       output_format=output_format)
            duration = _probe_duration(out_file)
            if duration and duration > 0:
                return str(out_file), duration
            last_err = "合成后无法探测时长"
            out_file.unlink(missing_ok=True)
        except RuntimeError as exc:
            last_err = str(exc)
    return None, f"{gender}口播自动生成失败: {last_err}"
