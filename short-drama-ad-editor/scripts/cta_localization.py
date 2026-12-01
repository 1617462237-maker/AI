#!/usr/bin/env python3
"""v2.2.1 共享 CTA 语言/文案/口播/排版策略。仅做策略，不做生成调用。

与 v2.7 的区别：多语言识别与口播校验一律「降级不阻断」。
未知/未标语种 → 降级英语并标记 degraded；同语种口播缺失 → 降级英语并标记，
流程继续，不再把整剧 blocked。
"""
import re
from pathlib import Path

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
    "pt": {"locale": "pt-BR", "aliases": ["葡萄牙语", "葡语", "portuguese", "pt", "pt-br"],
           "lines": ["Assista aos próximos episódios", "GRÁTIS"],
           "text": "Assista aos próximos episódios grátis!", "emphasis": "GRÁTIS"},
    "ja": {"locale": "ja-JP", "aliases": ["日语", "日文", "japanese", "ja", "ja-jp"],
           "lines": ["続きのエピソードを", "無料で視聴"],
           "text": "続きのエピソードを無料で視聴！", "emphasis": "無料で視聴"},
    "ko": {"locale": "ko-KR", "aliases": ["韩语", "韩文", "korean", "ko", "ko-kr"],
           "lines": ["다음 에피소드를", "무료로 시청하세요"],
           "text": "다음 에피소드를 무료로 시청하세요!", "emphasis": "무료로 시청하세요"},
}

# 已识别但未配置的语种标记：明确提示降级，不静默当英语
KNOWN_UNSUPPORTED = {
    "法语": "fr", "法文": "fr", "德语": "de", "德文": "de", "俄语": "ru", "俄文": "ru",
    "阿拉伯语": "ar", "意大利语": "it", "菲律宾语": "fil", "土耳其语": "tr",
    "中文": "zh", "汉语": "zh", "普通话": "zh", "乌尔都语": "ur", "孟加拉语": "bn",
    "french": "fr", "german": "de", "russian": "ru", "arabic": "ar",
    "italian": "it", "filipino": "fil", "turkish": "tr", "chinese": "zh",
}


def normalize_language(value, strict=True):
    """解析语种标注。strict=False 时未知语种返回 None，由调用方降级英语。"""
    token = str(value).strip().casefold().replace("_", "-")
    for code, profile in PROFILES.items():
        if token in profile["aliases"] or token == profile["locale"].casefold():
            return code
    if strict:
        raise ValueError(f"未配置的CTA语言标注: {value}；本版降级英语并在状态标记 degraded")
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
    for marker in KNOWN_UNSUPPORTED:
        if re.search(r"[\u4e00-\u9fff]", marker):
            if marker in lower:
                unsupported.add(marker)
        elif re.search(r"(?<![a-z0-9])" + marker + r"(?![a-z0-9])", lower):
            unsupported.add(marker)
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
    return found, unsupported


def resolve_language(source_path, explicit=None):
    """解析目标语种，永不抛错：未知/冲突/未标注 → 降级英语并标记 degraded。"""
    if explicit and explicit != "auto":
        code = normalize_language(explicit, strict=False)
        if code:
            return {"code": code, "locale": PROFILES[code]["locale"], "source": "explicit",
                    "degraded": False, "degraded_reason": None}
        return {"code": "en", "locale": "en-US", "source": "explicit",
                "degraded": True, "degraded_reason": f"显式语种未配置({explicit})，降级英语"}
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
        return {"code": "en", "locale": "en-US", "source": "folder",
                "degraded": True, "degraded_reason": f"冲突语种标注{sorted(codes)}，降级英语"}
    if unsupported:
        return {"code": "en", "locale": "en-US", "source": "folder",
                "degraded": True, "degraded_reason": f"已识别未支持语种{sorted(unsupported)}，降级英语"}
    if codes:
        code = next(iter(codes))
        return {"code": code, "locale": PROFILES[code]["locale"], "source": origin,
                "degraded": False, "degraded_reason": None}
    return {"code": "en", "locale": "en-US", "source": "default_english",
            "degraded": True, "degraded_reason": "素材文件夹无语言标注，默认英语"}


def build_cta_config(source_path, explicit=None):
    language = resolve_language(source_path, explicit)
    profile = PROFILES[language["code"]]
    return {"language": language["code"], "locale": profile["locale"],
            "detected_from": language["source"], "text": profile["text"],
            "lines": list(profile["lines"]), "emphasis": profile["emphasis"],
            "voice_locale": profile["locale"], "voice_style": "energetic_male",
            "start_seconds": 0.5, "voice_status": "degraded_to_en" if language["degraded"] else "pending",
            "degraded": language["degraded"], "degraded_reason": language["degraded_reason"],
            "fontfile": None,
            "voice_request": {"text": profile["text"], "locale": profile["locale"],
                              "style": "energetic_male", "review_required": True}}


def validate_voiceover(cta, voiceover_path, declared_language):
    """校验口播；返回 (ok, reason) 而不是抛异常，供调用方降级英语。"""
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
    names = {"th": ["tahoma.ttf", "leelawui.ttf"], "ja": ["meiryo.ttc", "msgothic.ttc"],
             "ko": ["malgun.ttf"]}.get(cta["language"], ["arial.ttf", "tahoma.ttf"])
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
