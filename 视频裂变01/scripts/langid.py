#!/usr/bin/env python3
"""
langid.py -- 本地语种识别（不联网、不调外部 API）

链路: ffmpeg 抽音轨片段 -> vibe-server.exe (whisper.cpp) 本地转写 -> 文本+字形打分 -> 语种

为什么不用 vibe 的 `--detect-language`:
    实测 vibe-server 2.0 / whisper.cpp 这版，`--detect-language` 只返回空串，
    语言检测结果没有从 Rust 层透出来。所以改成"用 --language auto 转写，
    再按转写文本判语种"——whisper 自己会挑最可能的语言，文本本身就是证据。

为什么不能直接信 auto:
    whisper 对印尼语/马来语几乎不分（共用 70%+ 词汇），会随机挑一个。
    所以拉丁文本再过一层词典打分，用 exclusive 词对（tidak/tak、istri/isteri、
    uang/wang、karena/kerana…）才判得开。

对外接口:
    detect_video(path) -> dict(lang, label, conf, evidence, text, seconds)
    lang_label(code)  -> 中文目录名
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------- #
# 外部依赖定位
# --------------------------------------------------------------------------- #

VIBE_SERVER = Path(os.environ.get("LOCALAPPDATA", "")) / "vibe" / "vibe-server.exe"

MODEL_GLOBS = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "vibe" / "models",
    Path(os.environ.get("APPDATA", "")) / "vibe" / "models",
    Path.home() / "whispercpp",
    Path.home() / ".cache" / "vibe",
]

# 模型优先级：越大越准，但 small 已经够判语种
_MODEL_ORDER = {"large-v3": 0, "large-v2": 1, "large": 2, "medium": 3, "small": 4, "base": 5, "tiny": 6}


def find_model(explicit: str | None = None) -> Path:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"指定的模型不存在: {explicit}")

    env = os.environ.get("VIBE_ASR_MODEL")
    if env and Path(env).is_file():
        return Path(env)

    found: list[Path] = []
    for d in MODEL_GLOBS:
        if d.is_dir():
            found += [p for p in d.glob("ggml-*.bin") if p.is_file() and p.stat().st_size > 20 * 1024 * 1024]

    def rank(p: Path) -> int:
        name = p.name.lower()
        for key, order in _MODEL_ORDER.items():
            if key in name:
                return order
        return 9

    if not found:
        raise FileNotFoundError(
            "找不到 whisper 模型 (ggml-*.bin)。\n"
            "  先装 Vibe 桌面端，或把模型放到 C:\\Users\\<你>\\whispercpp\\，\n"
            "  或用 vibe-server pull <模型直链> -o <目录> 下载后 --model 指定。"
        )
    return sorted(found, key=rank)[0]


def find_server(explicit: str | None = None) -> Path:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"指定的 vibe-server 不存在: {explicit}")
    if VIBE_SERVER.is_file():
        return VIBE_SERVER
    which = shutil.which("vibe-server")
    if which:
        return Path(which)
    raise FileNotFoundError(
        "找不到 vibe-server.exe。装 Vibe 桌面端（vibe_3.4.0_x64-setup.exe）后它会在 "
        "%LOCALAPPDATA%\\vibe\\vibe-server.exe，或用 --server 指定路径。"
    )


# --------------------------------------------------------------------------- #
# 转写
# --------------------------------------------------------------------------- #

_TAG_RE = re.compile(r"\[[^\]]{0,40}\]")  # [suara air] / [_TT_100] / [_BEG_] 这类事件标记
_PAREN_RE = re.compile(r"[\(\*]([^\)\*]{0,40})[\)\*]")  # (suara menarik) / *Bukit* 这类拟声标记
_NONSPEECH = {
    "suara", "bunyi", "musik", "music", "tertawa", "tawa", "laughter", "tertawaan",
    "gunshot", "gunshots", "tembakan", "tepuk", "applause", "noise", "silence", "hening",
    "berteriak", "teriakan", "jeritan", "scream", "screaming", "menarik", "napas",
    "breath", "batuk", "cough", "hujan", "air", "angin", "dering", "telepon", "bukit",
}


def clean_text(raw: str) -> str:
    """去掉 whisper 打出来的非语音事件标记，只留台词。"""
    def repl(m: re.Match) -> str:
        words = re.findall(r"[a-z]+", m.group(1).lower())
        return " " if words and all(w in _NONSPEECH for w in words) else m.group(0)

    text = _PAREN_RE.sub(repl, raw or "")
    text = _TAG_RE.sub(" ", text)
    text = text.replace("_BEG_", " ")
    return re.sub(r"\s+", " ", text).strip()


def _run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )


def probe_duration(path: Path) -> float:
    r = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
              "-of", "default=nw=1:nk=1", str(path)], timeout=60)
    try:
        return float((r.stdout or "0").strip() or 0)
    except ValueError:
        return 0.0


def extract_wav(src: Path, start: float, seconds: float, out: Path) -> Path:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if start > 0:
        cmd += ["-ss", f"{start:.2f}"]
    cmd += ["-t", f"{seconds:.2f}", "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000", "-af", "highpass=f=80", str(out)]
    r = _run(cmd, timeout=180)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 2000:
        raise RuntimeError(f"抽音失败: {src.name} @{start:.1f}s -> {r.stderr.strip()[:200]}")
    return out


def transcribe(wav: Path, model: Path, server: Path, threads: int = 6) -> str:
    r = _run([str(server), "transcribe", "--language", "auto", "--threads", str(threads),
              str(model), str(wav)], timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"vibe-server 转写失败: {r.stderr.strip()[:300]}")
    return clean_text(r.stdout or "")


# --------------------------------------------------------------------------- #
# 字形判定
# --------------------------------------------------------------------------- #

_SCRIPT_RANGES: list[tuple[str, int, int]] = [
    ("ja", 0x3040, 0x30FF),   # 平假名 + 片假名
    ("ko", 0xAC00, 0xD7AF),   # 韩文音节
    ("th", 0x0E00, 0x0E7F),   # 泰文
    ("lo", 0x0E80, 0x0EFF),   # 老挝文
    ("my", 0x1000, 0x109F),   # 缅甸文
    ("km", 0x1780, 0x17FF),   # 高棉文
    ("ar", 0x0600, 0x06FF),   # 阿拉伯文
    ("he", 0x0590, 0x05FF),   # 希伯来文
    ("ru", 0x0400, 0x04FF),   # 西里尔文
    ("hi", 0x0900, 0x097F),   # 天城文
    ("ta", 0x0B80, 0x0BFF),   # 泰米尔文
    ("te", 0x0C00, 0x0C7F),   # 泰卢固文
    ("bn", 0x0980, 0x09FF),   # 孟加拉文
    ("zh", 0x4E00, 0x9FFF),   # 汉字（放最后，日文里也有汉字）
]

_VI_CHARS = set("ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹý")


def script_vote(text: str) -> tuple[str | None, float]:
    """按字符集投票。返回 (语种代码, 该文字占比)。"""
    counts: dict[str, int] = {}
    total_letters = 0
    for ch in text:
        if not ch.isalpha():
            continue
        total_letters += 1
        cp = ord(ch)
        for code, lo, hi in _SCRIPT_RANGES:
            if lo <= cp <= hi:
                counts[code] = counts.get(code, 0) + 1
                break

    if total_letters == 0:
        return None, 0.0

    if counts.get("ja", 0) >= 2:  # 有假名就是日文，不管汉字多少
        return "ja", counts["ja"] / total_letters
    if not counts:
        return None, 0.0

    code, n = max(counts.items(), key=lambda kv: kv[1])
    ratio = n / total_letters
    if ratio >= 0.25:
        return code, ratio
    return None, ratio


# --------------------------------------------------------------------------- #
# 拉丁字母词典（只收区分度高的词，别收通用词）
# --------------------------------------------------------------------------- #

_LEX: dict[str, dict[str, float]] = {
    "en": {
        "the": 1.0, "you": 1.0, "and": 1.0, "is": 0.8, "are": 1.0, "to": 0.5, "of": 0.6,
        "what": 1.0, "that": 1.0, "don't": 1.2, "i'm": 1.2, "it's": 1.0, "not": 0.8,
        "have": 0.8, "was": 0.8, "were": 0.8, "will": 0.8, "your": 0.9, "my": 0.6,
        "her": 0.7, "him": 0.9, "they": 0.8, "this": 0.7, "with": 0.7, "for": 0.6,
        "just": 0.9, "know": 0.9, "want": 0.9, "like": 0.6, "can't": 1.1, "didn't": 1.1,
        "would": 0.8, "there": 0.8, "about": 0.8, "how": 0.7, "why": 0.7, "who": 0.7,
    },
    "es": {
        "que": 1.0, "de": 0.6, "la": 0.9, "el": 0.9, "los": 0.9, "las": 0.9,
        "no": 0.6, "y": 0.5, "en": 0.6, "un": 0.7, "una": 0.9, "por": 0.9,
        "con": 0.8, "para": 0.9, "mi": 0.8, "te": 0.7, "se": 0.5, "lo": 0.7,
        "es": 0.8, "está": 1.1, "estás": 1.1, "muy": 1.0, "pero": 1.0, "qué": 1.1,
        "cómo": 1.1, "porqué": 1.0, "tú": 1.0, "yo": 0.9, "ella": 0.9, "él": 0.7,
        "nos": 0.7, "les": 0.7, "esto": 1.0, "eso": 0.9, "aquí": 1.0, "ahora": 1.0,
        "nada": 0.9, "todo": 0.8, "quiero": 1.1, "puedo": 1.0, "sabes": 1.0,
    },
    "pt": {
        "não": 1.3, "você": 1.3, "que": 0.8, "de": 0.5, "para": 0.9, "com": 0.8,
        "isso": 1.2, "isto": 1.0, "muito": 1.1, "meu": 1.0, "minha": 1.1,
        "é": 0.9, "está": 0.9, "eu": 0.9, "ele": 0.8, "ela": 0.8, "nós": 0.9,
        "aqui": 0.9, "agora": 1.0, "obrigado": 1.3, "obrigada": 1.3, "vocês": 1.3,
        "também": 1.1, "porque": 1.0, "quero": 1.1, "posso": 1.0, "sabe": 1.0,
        "um": 0.8, "uma": 0.9, "foi": 0.9, "ser": 0.8, "tem": 0.8, "vou": 0.9,
    },
    "id": {
        "yang": 1.2, "tidak": 1.4, "aku": 1.1, "kamu": 1.1, "saya": 1.0, "ini": 0.7,
        "itu": 0.7, "dan": 0.8, "untuk": 1.0, "dengan": 0.9, "karena": 1.5, "bisa": 1.2,
        "sudah": 0.9, "belum": 1.0, "apa": 0.8, "kenapa": 1.2, "bagaimana": 1.0,
        "mau": 1.1, "saja": 1.1, "aja": 1.2, "banget": 1.5, "gak": 1.5, "nggak": 1.5,
        "enggak": 1.5, "gue": 1.3, "gua": 1.2, "dong": 1.4, "sih": 1.4, "deh": 1.3,
        "udah": 1.3, "uang": 1.5, "istri": 1.5, "suami": 1.0, "orang": 0.8, "rumah": 1.0,
        "makan": 1.0, "minum": 1.0, "anak": 0.9, "ibu": 0.9, "bapak": 1.0, "kakak": 1.0,
        "maaf": 1.1, "terima": 1.1, "kasih": 0.9, "selamat": 1.0, "tunggu": 1.0,
        "pergi": 0.9, "datang": 0.9, "pulang": 1.1, "kerja": 1.0, "sakit": 1.0,
        "mati": 1.0, "bunuh": 1.1, "dendam": 1.2, "kekuatan": 1.2, "kembali": 1.0,
        "membalas": 1.2, "sialan": 1.3, "duitan": 1.4, "gimana": 1.3, "siapa": 0.9,
        "tahu": 1.0, "tau": 1.0, "bikin": 1.2, "cuma": 1.2, "masih": 1.0, "harus": 1.1,
        "sekarang": 1.1, "nanti": 1.0, "disini": 1.2, "kesini": 1.2, "bangun": 1.0,
        # 封面/CTA 高频词：tautan vs pautan、menonton 是两边都用，不给马来语记分
        "tautan": 1.6, "menonton": 0.8, "tonton": 0.8, "klik": 1.2, "episode": 0.6,
        "lengkapnya": 1.3, "versi": 0.9, "bawah": 1.0, "semua": 1.0, "kalian": 1.2,
        # 短剧台词高频词（10~15 秒一条的素材常常只有一两句，词表不够就会判"未识别"）
        "tolong": 1.4, "selamatkan": 1.4, "anakku": 1.4, "dia": 1.0, "cepat": 1.2,
        "buka": 1.1, "pintu": 1.2, "tinggal": 1.1, "jangan": 1.2, "ayo": 1.2,
        "pasti": 1.0, "dimana": 1.2, "kemana": 1.2, "sini": 1.0, "sana": 1.0,
        "darah": 1.2, "dokter": 1.2, "sekolah": 1.1, "guru": 1.1, "teman": 1.1,
        "bos": 1.2, "tuan": 1.2, "nyonya": 1.4, "pembantu": 1.4, "menikah": 1.3,
        "cerai": 1.4, "hamil": 1.3, "bayi": 1.2, "tembak": 1.2, "pistol": 1.2,
        "polisi": 1.4, "penjara": 1.3, "hakim": 1.2, "pengacara": 1.3, "warisan": 1.3,
        "perusahaan": 1.2, "kontrak": 1.1, "janji": 1.2, "bohong": 1.3, "benar": 1.0,
        "salah": 1.0, "permisi": 1.3, "kabar": 1.2, "cantik": 1.2, "ganteng": 1.3,
        "gila": 1.2, "bodoh": 1.2, "astaga": 1.4, "bukan": 1.2, "ingin": 1.0,
        "benci": 1.2, "takut": 1.1, "marah": 1.2, "sedih": 1.2, "senang": 1.1,
        "bahagia": 1.2, "ayah": 1.1, "mama": 1.0, "papa": 1.0, "sayang": 1.1,
        "kaya": 1.1, "miskin": 1.2, "harta": 1.2, "utang": 1.3, "hutang": 1.2,
        "malu": 1.2, "berhenti": 1.2, "mulai": 1.0, "salahkan": 1.2, "bunuh": 1.2,
    },
    "ms": {
        "tak": 1.5, "kerana": 1.6, "boleh": 1.3, "awak": 1.4, "kau": 1.2, "wang": 1.6,
        "filem": 1.6, "pautan": 1.6, "cakap": 1.3, "hendak": 1.3,
        "isteri": 1.6, "polis": 1.4, "hospital": 1.3, "kereta": 1.2, "bas": 0.8,
        "lah": 1.1, "je": 1.3, "kot": 1.3, "takkan": 1.4, "memang": 0.9, "sangat": 0.8,
        "mereka": 0.8, "sini": 0.9, "situ": 1.0, "sana": 0.9, "tetapi": 1.0,
        "sudah": 0.7, "belum": 0.8, "suka": 0.8, "mahu": 1.3, "bila": 1.0, "macam": 1.1,
        "kita": 1.0, "kami": 1.0, "mereka": 0.9, "bagaimana": 0.9, "mengapa": 1.0,
    },
    "vi": {
        "không": 1.3, "được": 1.2, "người": 1.2, "những": 1.1, "chúng": 1.2,
        "tôi": 1.2, "bạn": 1.0, "anh": 1.0, "chị": 1.0, "em": 0.8, "của": 1.2,
        "này": 1.0, "đó": 0.9, "với": 1.0, "cho": 0.9, "một": 1.0, "là": 0.9,
        "có": 0.8, "thì": 1.0, "mà": 1.0, "đã": 1.1, "sẽ": 1.0, "rồi": 1.1,
    },
    "fr": {
        "je": 1.0, "tu": 1.0, "vous": 1.0, "nous": 1.0, "est": 0.8, "pas": 1.2,
        "que": 0.8, "qui": 1.1, "pour": 1.0, "avec": 1.0, "mais": 1.1, "mon": 0.9,
        "moi": 1.0, "toi": 1.0, "c'est": 1.2, "votre": 1.2, "être": 1.2, "fait": 0.9,
    },
    "de": {
        "ich": 1.0, "du": 0.9, "sie": 0.9, "nicht": 1.3, "und": 0.9, "ist": 0.8,
        "das": 1.0, "ein": 0.9, "eine": 1.0, "mit": 1.0, "für": 1.0, "aber": 1.1,
        "wir": 1.0, "haben": 1.0, "was": 0.8, "wie": 0.9, "mir": 1.0, "dich": 1.0,
    },
}

# 同词形归属多语时按出现计一次，避免长句重复刷分
_TOKEN_RE = re.compile(r"[a-zà-ỹ']+", re.IGNORECASE)

_ID_PREFIXES = ("menge", "meny", "memper", "diper", "mem", "men", "meng", "pen", "pem",
                "peng", "peny", "ber", "ter", "per", "me", "di", "pe", "se", "ke")
_ID_SUFFIXES = ("kannya", "annya", "kan", "nya", "an", "lah", "kah", "pun", "i")


def _stems(tok: str) -> set[str]:
    """印尼语/马来语的轻量词干还原：menonton->tonton, tautannya->tautan。

    只用于 id/ms 两张表，别拿它去匹配英语（会把 being 削成 be 反而误伤）。
    """
    out = {tok}
    for p in _ID_PREFIXES:
        if tok.startswith(p) and len(tok) - len(p) >= 3:
            base = tok[len(p):]
            out.add(base)
            if p in ("men", "pen", "mem", "pem", "meng", "peng", "meny", "peny") and base[:1] in "aeiou":
                # menonton -> tonton / memukul -> pukul / mengambil -> ambil(k 复原)
                for add in ("t", "p", "k", "s", "d"):
                    out.add(add + base)
                if base.startswith("ambi"):
                    out.add("ambil")
            for sfx in _ID_SUFFIXES:
                if base.endswith(sfx) and len(base) - len(sfx) >= 3:
                    out.add(base[: -len(sfx)])
            break
    for sfx in _ID_SUFFIXES:
        if tok.endswith(sfx) and len(tok) - len(sfx) >= 3:
            out.add(tok[: -len(sfx)])
            break
    return out


def _weight(table: dict[str, float], tok: str, stems: set[str] | None) -> float:
    w = table.get(tok, 0.0)
    if w:
        return w
    if stems:
        for s in stems:
            w2 = table.get(s, 0.0)
            if w2 > w:
                w = w2
    return w


def _tokenize(text: str) -> list[str]:
    return [t.lower().replace("’", "'") for t in _TOKEN_RE.findall(text)]


def lexicon_vote(text: str) -> tuple[str | None, dict[str, float], dict[str, int]]:
    toks = _tokenize(text)
    scores: dict[str, float] = {}
    hits: dict[str, int] = {}
    if not toks:
        return None, scores, hits

    seen: dict[str, int] = {}
    for t in toks:
        seen[t] = seen.get(t, 0) + 1

    for lang, table in _LEX.items():
        s = 0.0
        n = 0
        use_stem = lang in ("id", "ms")
        for tok, cnt in seen.items():
            w = _weight(table, tok, _stems(tok) if use_stem else None)
            if w:
                # 同一个词最多按 2 次计，长视频里反复出现不该垄断票数
                s += w * min(cnt, 2)
                n += 1
        if s > 0:
            scores[lang] = round(s, 2)
            hits[lang] = n

    if not scores:
        return None, scores, hits
    best = max(scores.items(), key=lambda kv: kv[1])[0]
    return best, scores, hits


# --------------------------------------------------------------------------- #
# 语种 -> 中文目录名
# --------------------------------------------------------------------------- #

LABELS = {
    "zh": "中文", "en": "英语", "id": "印尼语", "ms": "马来语", "th": "泰语",
    "vi": "越南语", "es": "西班牙语", "pt": "葡萄牙语", "ja": "日语", "ko": "韩语",
    "ar": "阿拉伯语", "ru": "俄语", "hi": "印地语", "fr": "法语", "de": "德语",
    "km": "高棉语", "my": "缅甸语", "lo": "老挝语", "ta": "泰米尔语",
    "te": "泰卢固语", "bn": "孟加拉语", "he": "希伯来语",
}
CODE_BY_LABEL = {v: k for k, v in LABELS.items()}
FOLDER_LABELS = list(LABELS.values())


def lang_label(code: str | None) -> str:
    if not code:
        return "未识别"
    return LABELS.get(code, code)


# --------------------------------------------------------------------------- #
# 主判定
# --------------------------------------------------------------------------- #

@dataclass
class LangResult:
    path: str
    code: str | None
    label: str
    conf: float
    evidence: int
    method: str
    text: str = ""
    seconds: float = 0.0
    scores: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "path": self.path, "code": self.code, "label": self.label,
            "conf": round(self.conf, 3), "evidence": self.evidence,
            "method": self.method, "seconds": round(self.seconds, 1),
            "text": self.text[:300], "scores": self.scores,
        }


def _windows(duration: float, count: int, sec: float) -> list[tuple[float, float]]:
    """按比例取窗口，避开片头 0~2 秒的台标/黑场。"""
    if duration <= sec + 2:
        return [(0.0, max(duration - 0.2, 1.0))]
    spots = [0.12, 0.45, 0.72, 0.28, 0.60][:count]
    out = []
    for f in spots:
        start = max(1.0, min(duration - sec - 0.5, duration * f))
        out.append((round(start, 2), sec))
    return out


def detect_video(
    path: str | Path,
    model: Path | None = None,
    server: Path | None = None,
    max_windows: int = 2,
    window_sec: float = 15.0,
    threads: int = 6,
    min_conf: float = 0.55,
    min_evidence: int = 2,
    default_code: str | None = None,
) -> LangResult:
    path = Path(path)
    model = model or find_model()
    server = server or find_server()

    duration = probe_duration(path)
    text_parts: list[str] = []
    used = 0.0
    tmpdir = Path(tempfile.mkdtemp(prefix="langid_"))
    try:
        wins = _windows(duration, max_windows, window_sec)
        for idx, (start, sec) in enumerate(wins):
            wav = tmpdir / f"w{idx}.wav"
            try:
                extract_wav(path, start, sec, wav)
                text_parts.append(transcribe(wav, model, server, threads))
                used += min(sec, max(duration - start, 0))
            except Exception:
                continue
            # 第一段就够有把握时不再抽第二段
            if idx == 0 and len(wins) > 1:
                early = " ".join(text_parts).strip()
                code, ratio = script_vote(early)
                best, scores, hits = lexicon_vote(early)
                if code and ratio >= 0.5:
                    break
                if best and hits.get(best, 0) >= min_evidence and scores:
                    total = sum(scores.values()) or 1.0
                    if scores[best] / total >= 0.72:
                        break
        # 两段都是纯音乐/无台词时，再给一次更长的窗口，别直接判"未识别"
        if not " ".join(text_parts).strip() and duration > 6:
            wav = tmpdir / "w_fallback.wav"
            try:
                extract_wav(path, max(0.0, duration * 0.5 - 15), min(30.0, duration), wav)
                text_parts.append(transcribe(wav, model, server, threads))
            except Exception:
                pass
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    text = re.sub(r"\s+", " ", " ".join(t for t in text_parts if t)).strip()

    # 1) 字形优先（泰/中/日/韩/阿/俄/越 这类靠字符就能定）
    code, ratio = script_vote(text)
    if code:
        return LangResult(str(path), code, lang_label(code), min(0.99, 0.6 + ratio), 99,
                          f"script({ratio:.0%})", text, used)

    if _VI_CHARS & set(text.lower()):
        n = len([c for c in text.lower() if c in _VI_CHARS])
        if n >= 2:
            return LangResult(str(path), "vi", lang_label("vi"), 0.9, n, "diacritics", text, used)

    # 2) 拉丁词典
    best, scores, hits = lexicon_vote(text)
    if not best:
        code = default_code
        return LangResult(str(path), code, lang_label(code), 0.0, 0,
                          "no-speech" if not text else "no-match", text, used, scores)

    total = sum(scores.values()) or 1.0
    conf = scores[best] / total
    ev = hits.get(best, 0)

    # 3) 印尼语 vs 马来语：先按"语族"给结论，只有马来语专属词够硬才拆出去
    if best in ("id", "ms"):
        id_s, ms_s = scores.get("id", 0.0), scores.get("ms", 0.0)
        fam = id_s + ms_s
        fam_conf = fam / total if total else 0.0
        fam_ev = hits.get("id", 0) + hits.get("ms", 0)
        ms_strong = ms_s >= 3.0 and ms_s > id_s * 1.3 and hits.get("ms", 0) >= 2
        if ms_strong:
            best, conf, ev = "ms", fam_conf, fam_ev
        elif default_code == "ms":
            best, conf, ev = "ms", fam_conf, fam_ev
        else:
            # 默认口径：印马不分时算印尼语（用户 2026-12-11 定的规则）
            best, conf, ev = "id", fam_conf, fam_ev

    strong_single = ev == 1 and scores.get(best, 0.0) >= 1.4
    if conf < min_conf or (ev < min_evidence and not strong_single):
        code = default_code
        if code and code == best:
            return LangResult(str(path), code, lang_label(code), conf, ev, "low-conf->default",
                              text, used, scores)
        return LangResult(str(path), None, "未识别", conf, ev, "low-conf", text, used, scores)

    return LangResult(str(path), best, lang_label(best), conf, ev, "lexicon", text, used, scores)


def detect_cached(path: Path, cache: dict, **kw) -> LangResult:
    st = path.stat()
    key = f"{path.name}|{st.st_size}|{int(st.st_mtime)}"
    if key in cache:
        d = cache[key]
        return LangResult(**{**d, "path": str(path)})
    res = detect_video(path, **kw)
    cache[key] = res.as_dict()
    cache[key].pop("path", None)
    return res


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="单文件语种识别自测")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--model")
    ap.add_argument("--server")
    ap.add_argument("--windows", type=int, default=2)
    ap.add_argument("--threads", type=int, default=6)
    ap.add_argument("--default-lang", default=None, help="拉丁文本证据不足时落到哪个语种代码")
    a = ap.parse_args()

    model = find_model(a.model)
    server = find_server(a.server)
    print(f"model  : {model}")
    print(f"server : {server}\n")
    for f in a.files:
        r = detect_video(f, model=model, server=server, max_windows=a.windows,
                         threads=a.threads, default_code=a.default_lang)
        print(f"{Path(f).name}\n  -> {r.label} ({r.code}) conf={r.conf:.2f} ev={r.evidence} "
              f"[{r.method}] {r.seconds:.0f}s\n  {r.text[:160]}")
        print(json.dumps(r.scores, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
