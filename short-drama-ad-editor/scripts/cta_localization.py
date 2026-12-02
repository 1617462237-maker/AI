#!/usr/bin/env python3
"""v2.2.2 共享 CTA 语言/文案/口播/排版策略。仅做策略，不做生成调用。

与 v2.2.1 的区别（多语言轨道 B CTA 优化）：
  1. 语言库从 9 语种扩到 ElevenLabs 多语言全量（29 语种）。
  2. 「降级英语」一律取消：只要素材文件夹标注了某种语言，就生成该语言的文字+口播；
     只有「完全无标注」才默认英语。已识别但库外语言 → 标记待处理（补译文），绝不英语顶替。
  3. 新增男女双声线（Liam / Laura）与 ElevenLabs TTS 参数。
"""
import re
from pathlib import Path

# ── 语种库（29 种，ElevenLabs 多语言覆盖范围）──────────────────────────────
# 每个 profile：locale / aliases(中英别名+代码+locale) / lines(分行) / text(整句) / emphasis(强调词)
PROFILES = {
    "en": {"locale": "en-US", "aliases": ["英语", "英文", "english", "en", "en-us"],
           "lines": ["Watch the next episodes", "for", "FREE"],
           "text": "Watch the next episodes for free!", "emphasis": "FREE"},
    "th": {"locale": "th-TH", "aliases": ["泰语", "泰文", "thai", "th", "th-th"],
           "lines": ["ดูตอนต่อไป", "ฟรี"], "text": "ดูตอนต่อไปฟรี!", "emphasis": "ฟรี"},
    "id": {"locale": "id-ID", "aliases": ["印尼语", "印度尼西亚语", "印尼", "印尼文", "indonesian", "bahasa indonesia", "id", "id-id"],
           "lines": ["Tonton episode selanjutnya", "GRATIS"],
           "text": "Tonton episode selanjutnya gratis!", "emphasis": "GRATIS"},
    "vi": {"locale": "vi-VN", "aliases": ["越南语", "越南文", "vietnamese", "vi", "vi-vn"],
           "lines": ["Xem các tập tiếp theo", "MIỄN PHÍ"],
           "text": "Xem các tập tiếp theo miễn phí!", "emphasis": "MIỄN PHÍ"},
    "ms": {"locale": "ms-MY", "aliases": ["马来语", "马来文", "malay", "ms", "ms-my"],
           "lines": ["Tonton episod seterusnya", "PERCUMA"],
           "text": "Tonton episod seterusnya secara percuma!", "emphasis": "PERCUMA"},
    "es": {"locale": "es-ES", "aliases": ["西班牙语", "西语", "spanish", "es", "es-es"],
           "lines": ["Mira los próximos episodios", "GRATIS"],
           "text": "¡Mira los próximos episodios gratis!", "emphasis": "GRATIS"},
    "pt": {"locale": "pt-BR", "aliases": ["葡萄牙语", "葡语", "portuguese", "pt", "pt-br", "pt-pt"],
           "lines": ["Assista aos próximos episódios", "GRÁTIS"],
           "text": "Assista aos próximos episódios grátis!", "emphasis": "GRÁTIS"},
    "ja": {"locale": "ja-JP", "aliases": ["日语", "日文", "japanese", "ja", "ja-jp"],
           "lines": ["続きのエピソードを", "無料で視聴"],
           "text": "続きのエピソードを無料で視聴！", "emphasis": "無料で視聴"},
    "ko": {"locale": "ko-KR", "aliases": ["韩语", "韩文", "korean", "ko", "ko-kr"],
           "lines": ["다음 에피소드를", "무료로 시청하세요"],
           "text": "다음 에피소드를 무료로 시청하세요!", "emphasis": "무료로 시청하세요"},
    "fr": {"locale": "fr-FR", "aliases": ["法语", "法文", "french", "fr", "fr-fr"],
           "lines": ["Regardez les prochains épisodes", "GRATUITEMENT"],
           "text": "Regardez les prochains épisodes gratuitement !", "emphasis": "GRATUITEMENT"},
    "de": {"locale": "de-DE", "aliases": ["德语", "德文", "german", "de", "de-de"],
           "lines": ["Sieh dir die nächsten Folgen", "KOSTENLOS"],
           "text": "Sieh dir die nächsten Folgen kostenlos an!", "emphasis": "KOSTENLOS"},
    "ru": {"locale": "ru-RU", "aliases": ["俄语", "俄文", "russian", "ru", "ru-ru"],
           "lines": ["Смотрите следующие серии", "БЕСПЛАТНО"],
           "text": "Смотрите следующие серии бесплатно!", "emphasis": "БЕСПЛАТНО"},
    "ar": {"locale": "ar-SA", "aliases": ["阿拉伯语", "阿拉伯文", "arabic", "ar", "ar-sa"],
           "lines": ["شاهد الحلقات القادمة", "مجانًا"],
           "text": "شاهد الحلقات القادمة مجانًا!", "emphasis": "مجانًا"},
    "it": {"locale": "it-IT", "aliases": ["意大利语", "意语", "italian", "it", "it-it"],
           "lines": ["Guarda i prossimi episodi", "GRATIS"],
           "text": "Guarda i prossimi episodi gratis!", "emphasis": "GRATIS"},

    "fil": {"locale": "fil-PH", "aliases": ["菲律宾语", "菲语", "他加禄语", "filipino", "tagalog", "fil", "tl", "fil-ph"],
            "lines": ["Panoorin ang mga susunod na episode", "LIBRE"],
            "text": "Panoorin ang mga susunod na episode nang libre!", "emphasis": "LIBRE"},
    "tr": {"locale": "tr-TR", "aliases": ["土耳其语", "土语", "turkish", "tr", "tr-tr"],
           "lines": ["Sonraki bölümleri izle", "ÜCRETSİZ"],
           "text": "Sonraki bölümleri ücretsiz izle!", "emphasis": "ÜCRETSİZ"},
    "zh": {"locale": "zh-CN", "aliases": ["中文", "汉语", "普通话", "chinese", "zh", "zh-cn", "zh-tw"],
           "lines": ["免费观看后续剧集", "免费"],
           "text": "免费观看后续剧集！", "emphasis": "免费"},
    "nl": {"locale": "nl-NL", "aliases": ["荷兰语", "荷语", "dutch", "nl", "nl-nl"],
           "lines": ["Bekijk de volgende afleveringen", "GRATIS"],
           "text": "Bekijk de volgende afleveringen gratis!", "emphasis": "GRATIS"},
    "pl": {"locale": "pl-PL", "aliases": ["波兰语", "波语", "polish", "pl", "pl-pl"],
           "lines": ["Oglądaj kolejne odcinki", "ZA DARMO"],
           "text": "Oglądaj kolejne odcinki za darmo!", "emphasis": "ZA DARMO"},
    "hi": {"locale": "hi-IN", "aliases": ["印地语", "印度语", "hindi", "hi", "hi-in"],
           "lines": ["अगले एपिसोड देखें", "मुफ़्त में"],
           "text": "अगले एपिसोड मुफ़्त में देखें!", "emphasis": "मुफ़्त में"},
    "sv": {"locale": "sv-SE", "aliases": ["瑞典语", "瑞语", "swedish", "sv", "sv-se"],
           "lines": ["Se nästa avsnitt", "GRATIS"],
           "text": "Se nästa avsnitt gratis!", "emphasis": "GRATIS"},
    "da": {"locale": "da-DK", "aliases": ["丹麦语", "丹语", "danish", "da", "da-dk"],
           "lines": ["Se de næste afsnit", "GRATIS"],
           "text": "Se de næste afsnit gratis!", "emphasis": "GRATIS"},
    "no": {"locale": "nb-NO", "aliases": ["挪威语", "挪语", "norwegian", "no", "nb", "nb-no"],
           "lines": ["Se de neste episodene", "GRATIS"],
           "text": "Se de neste episodene gratis!", "emphasis": "GRATIS"},
    "fi": {"locale": "fi-FI", "aliases": ["芬兰语", "芬语", "finnish", "fi", "fi-fi"],
           "lines": ["Katso seuraavat jaksot", "ILMAISEKSI"],
           "text": "Katso seuraavat jaksot ilmaiseksi!", "emphasis": "ILMAISEKSI"},
    "el": {"locale": "el-GR", "aliases": ["希腊语", "希语", "greek", "el", "el-gr"],
           "lines": ["Δείτε τα επόμενα επεισόδια", "ΔΩΡΕΑΝ"],
           "text": "Δείτε τα επόμενα επεισόδια δωρεάν!", "emphasis": "ΔΩΡΕΑΝ"},
    "uk": {"locale": "uk-UA", "aliases": ["乌克兰语", "乌语", "ukrainian", "uk", "uk-ua"],
           "lines": ["Дивіться наступні серії", "БЕЗКОШТОВНО"],
           "text": "Дивіться наступні серії безкоштовно!", "emphasis": "БЕЗКОШТОВНО"},
    "cs": {"locale": "cs-CZ", "aliases": ["捷克语", "捷语", "czech", "cs", "cs-cz"],
           "lines": ["Sledujte další epizody", "ZDARMA"],
           "text": "Sledujte další epizody zdarma!", "emphasis": "ZDARMA"},
    "hu": {"locale": "hu-HU", "aliases": ["匈牙利语", "匈语", "hungarian", "hu", "hu-hu"],
           "lines": ["Nézd meg a következő részeket", "INGYEN"],
           "text": "Nézd meg a következő részeket ingyen!", "emphasis": "INGYEN"},
    "ro": {"locale": "ro-RO", "aliases": ["罗马尼亚语", "罗语", "romanian", "ro", "ro-ro"],
           "lines": ["Urmărește episoadele următoare", "GRATUIT"],
           "text": "Urmărește episoadele următoare gratuit!", "emphasis": "GRATUIT"},
}

# ── 声线（男女双声线）与 TTS 参数 ──────────────────────────────────────────
VOICES = {
    "male": {"id": "TX3LPaxmHKxFdv7VOQHJ", "name": "Liam"},
    "female": {"id": "FGY2WhTYpPnrIDTdsKH5", "name": "Laura"},
}

# ElevenLabs 多语言兜底声线（某语言主声线不支持时按序回退，仍输出目标语言）
FALLBACK_VOICES = {
    "male": [
        {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam"},
        {"id": "ErXwobaYiN019PkySvjV", "name": "Antoni"},
    ],
    "female": [
        {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel"},
        {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Bella"},
    ],
}

TTS_DEFAULTS = {
    "model_id": "eleven_v3",
    "voice_settings": {"stability": 0.5, "speed": 1.12},
    "output_format": "mp3_44100_128",
    "excited_tag": "[excited]",
}

# ── 字体映射（Windows 字体；含中文/西里尔/阿拉伯/希腊/泰/日/韩/天城文）─────
FONT_MAP = {
    "th": ["tahoma.ttf", "leelawui.ttf", "arial.ttf"],
    "ja": ["meiryo.ttc", "msgothic.ttc", "yugothib.ttc", "arial.ttf"],
    "ko": ["malgun.ttf", "malgunsl.ttf", "arial.ttf"],
    "zh": ["msyh.ttc", "simhei.ttf", "simsun.ttc", "arial.ttf"],
    "hi": ["nirmala.ttf", "mangal.ttf", "arial.ttf"],
    "ar": ["arial.ttf", "tahoma.ttf", "segoeui.ttf"],
    "ru": ["arial.ttf", "tahoma.ttf"],
    "uk": ["arial.ttf", "tahoma.ttf"],
    "el": ["arial.ttf", "tahoma.ttf"],
}
DEFAULT_FONTS = ["arial.ttf", "tahoma.ttf", "segoeui.ttf"]


def normalize_language(value, strict=True):
    """解析语种标注。strict=False 未知返回 None；strict=True 未知抛错（需补译文，不降级英语）。"""
    token = str(value).strip().casefold().replace("_", "-")
    for code, profile in PROFILES.items():
        if token in profile["aliases"] or token == profile["locale"].casefold():
            return code
    if strict:
        raise ValueError(f"未配置的CTA语言标注: {value}；需补充该语言译文，不降级英语")
    return None


def _tags(name):
    lower = name.casefold()
    found = set()
    unsupported = set()
    for code, profile in PROFILES.items():
        for alias in profile["aliases"]:
            if re.search("[\u4e00-\u9fff]", alias):
                if alias in lower:
                    found.add(code)
            elif re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", lower):
                found.add(code)
    for tag in re.findall(r"(?:语言|language|lang)\s*[:=：]\s*([^\]\[()（）,，;；]+)", lower):
        code = normalize_language(tag.strip(), strict=False)
        if code:
            found.add(code)
        else:
            unsupported.add(tag.strip())
    for tag in re.findall(r"[\[【(（]([^\]】)）]+)[\]】)）]", lower):
        token = tag.strip()
        code = normalize_language(token, strict=False)
        if code:
            found.add(code)
        elif token.endswith(("语", "文")) or re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", token):
            unsupported.add(token)
    # 识别形如「XX语/XX文」的语言标注（按分隔符切段，段内以语/文结尾且全CJK）。
    # 库外语言（如 斯瓦希里语）→ 标记待补译文，绝不静默默认英语。
    for seg in re.split(r"[^A-Za-z0-9\u4e00-\u9fff]+", lower):
        seg = seg.strip()
        if not seg or len(seg) > 8:
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]{1,7}[语文]", seg):
            code = normalize_language(seg, strict=False)
            if code:
                found.add(code)
            else:
                unsupported.add(seg)
    return found, unsupported


def resolve_language(source_path, explicit=None):
    """解析目标语种，永不抛错。

    返回 dict：code / locale / source / status / detected_raw / reason。
    status ∈ ok | default_english | pending_translation | conflict。
    - 仅「完全无标注」才 default_english（默认英语）。
    - 库外语言 → pending_translation（待补译文），绝不降级英语。
    - 冲突 → conflict（待人工确认）。
    """
    if explicit and explicit != "auto":
        code = normalize_language(explicit, strict=False)
        if code:
            return {"code": code, "locale": PROFILES[code]["locale"], "source": "explicit",
                    "status": "ok", "detected_raw": [str(explicit)], "reason": None}
        return {"code": None, "locale": None, "source": "explicit", "status": "pending_translation",
                "detected_raw": [str(explicit)], "reason": f"显式语种未配置({explicit})，需补充译文"}

    parts = [p for p in str(source_path).replace("\\", "/").rstrip("/").split("/") if p]
    name = parts[-1] if parts else ""
    codes, unsupported = _tags(name)
    origin = "folder"
    if not codes and len(parts) > 1:
        parent = parts[-2].strip("[]【】()（） ")
        code = normalize_language(parent, strict=False)
        if code:
            codes = {code}
            origin = "language_parent"
        elif parent.endswith(("语", "文")) or re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", parent.casefold()):
            unsupported.add(parent)

    if len(codes) > 1:
        return {"code": None, "locale": None, "source": "folder", "status": "conflict",
                "detected_raw": sorted(codes), "reason": f"冲突语种标注{sorted(codes)}，需人工确认"}
    if unsupported:
        return {"code": None, "locale": None, "source": "folder", "status": "pending_translation",
                "detected_raw": sorted(unsupported), "reason": f"已识别未配置语种{sorted(unsupported)}，需补充译文"}
    if codes:
        code = next(iter(codes))
        return {"code": code, "locale": PROFILES[code]["locale"], "source": origin,
                "status": "ok", "detected_raw": None, "reason": None}
    return {"code": "en", "locale": "en-US", "source": "default_english",
            "status": "default_english", "detected_raw": None,
            "reason": "素材文件夹无语言标注，默认英语"}


def excited_text(profile):
    """拼出带 [excited] 标签的 TTS 文案（句首 + 强调词前）。"""
    lines = [ln for ln in profile.get("lines", []) if ln]
    if not lines:
        return f"[excited] {profile['text'].strip()}"
    main = " ".join(lines).strip()
    emphasis = profile.get("emphasis")
    if emphasis:
        if emphasis in main:
            idx = main.index(emphasis)
            return f"[excited] {main[:idx].strip()} [excited] {main[idx:].strip()}"
        return f"[excited] {main} [excited] {emphasis}"
    return f"[excited] {main}"


def build_cta_config(source_path, explicit=None):
    """构建 CTA 配置。库外语言 → pending=True（待补译文），不降级英语。"""
    language = resolve_language(source_path, explicit)
    if language["status"] in ("pending_translation", "conflict"):
        return {"language": language.get("code"), "locale": language.get("locale"),
                "detected_from": language["source"], "status": language["status"],
                "pending": True, "pending_reason": language["reason"],
                "detected_raw": language.get("detected_raw"),
                "text": None, "lines": [], "emphasis": None,
                "voice_locale": None, "voice_style": "energetic_male",
                "start_seconds": 0.5, "voice_status": "pending_translation",
                "genders": ["male", "female"], "excited_text": None,
                "tts": {}, "fontfile": None}
    profile = PROFILES[language["code"]]
    tts = {}
    for gender in ("male", "female"):
        voice = VOICES[gender]
        tts[gender] = {"voice_id": voice["id"], "voice_name": voice["name"],
                       "text": excited_text(profile), "model_id": TTS_DEFAULTS["model_id"],
                       "voice_settings": dict(TTS_DEFAULTS["voice_settings"]),
                       "output_format": TTS_DEFAULTS["output_format"]}
    return {"language": language["code"], "locale": profile["locale"],
            "detected_from": language["source"], "status": language["status"],
            "pending": False, "pending_reason": None,
            "text": profile["text"], "lines": list(profile["lines"]),
            "emphasis": profile["emphasis"], "voice_locale": profile["locale"],
            "voice_style": "energetic_male", "start_seconds": 0.5,
            "voice_status": "pending", "genders": ["male", "female"],
            "excited_text": excited_text(profile), "tts": tts, "fontfile": None}


def validate_voiceover(cta, voiceover_path, declared_language):
    """校验外部口播；返回 (ok, reason)。缺文件/语种未知 → False，不降级英语（由调用方决定自动TTS）。"""
    if not voiceover_path or not Path(voiceover_path).is_file():
        return False, "同语种CTA口播文件缺失"
    if not declared_language:
        return False, "未声明口播语种"
    code = normalize_language(declared_language, strict=False)
    if code is None:
        return False, f"口播声明的语种未配置({declared_language})"
    if code != cta["language"]:
        return False, f"CTA文字({cta['language']})与口播({code})语种不一致"
    return True, None


def _font(cta):
    if cta.get("fontfile"):
        path = Path(cta["fontfile"])
        if not path.is_file():
            raise ValueError(f"CTA字体不存在: {path}")
        return path
    names = FONT_MAP.get(cta["language"], DEFAULT_FONTS)
    for name in names:
        path = Path("C:/Windows/Fonts") / name
        if path.is_file():
            return path
    raise ValueError(f"缺少{cta['language']}字体，请在CTA配置指定fontfile")


def _escape(text):
    return str(text).replace("\\", "/").replace(":", r"\:").replace("'", "’").replace("%", r"\%")


def cta_video_filter(cta, cta_y=700, add_text=True):
    filters = ["scale=720:1280:force_original_aspect_ratio=increase", "crop=720:1280",
               "setsar=1", "fps=30", "format=yuv420p"]
    if not add_text:
        return ",".join(filters)
    from PIL import ImageFont
    font_path = _font(cta)
    font = ImageFont.truetype(str(font_path), 40)
    lines = [line for line in cta["lines"] if line]
    center_y = max(250, min(800, int(cta_y or 700)))
    for index, line in enumerate(lines):
        emphasized = line == cta["emphasis"]
        base_size = 48 if emphasized else 36
        width = max(1, font.getlength(line))
        size = min(base_size, int(40 * 440 / width))
        if size < 22:
            raise ValueError("CTA文本过长，先调整本地化换行")
        y = center_y + (index - (len(lines) - 1) / 2) * 60
        filters.append(f"drawtext=fontfile='{_escape(font_path)}':text='{_escape(line)}':"
                       f"expansion=none:text_shaping=1:fontsize={size}:fontcolor={'yellow' if emphasized else 'white'}:"
                       f"borderw=3:bordercolor=black:x=130+(460-text_w)/2:y={y:.0f}:"
                       f"enable='gte(t,{float(cta.get('start_seconds', 0.5))})'")
    return ",".join(filters)
