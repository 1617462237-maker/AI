#!/usr/bin/env python3
"""v2.5 shared CTA language, copy, voice and typography policy. No generation calls."""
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


def normalize_language(value):
    token = str(value).strip().casefold().replace("_", "-")
    for code, profile in PROFILES.items():
        if token in profile["aliases"] or token == profile["locale"].casefold():
            return code
    raise ValueError(f"未配置的CTA语言标注: {value}；先配置译文、字体和同语种男声，禁止回退英语")


def _tags(name):
    lower = name.casefold()
    found = set()
    for code, profile in PROFILES.items():
        for alias in profile["aliases"]:
            if re.search("[\u4e00-\u9fff]", alias):
                if alias in lower:
                    found.add(code)
            elif re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", lower):
                found.add(code)
    # Explicit unknown tags must not silently become English.
    for marker in ["法语", "法文", "德语", "德文", "俄语", "俄文", "阿拉伯语", "意大利语", "菲律宾语", "土耳其语", "中文", "汉语", "普通话", "乌尔都语", "孟加拉语"]:
        if marker in lower:
            found.add(normalize_language(marker))
    for marker in ["french", "german", "russian", "arabic", "italian", "filipino", "turkish"]:
        if re.search(r"(?<![a-z0-9])" + marker + r"(?![a-z0-9])", lower):
            found.add(normalize_language(marker))
    for tag in re.findall(r"(?:语言|language|lang)\s*[:=：]\s*([^\]\[()（）,，;；]+)", lower):
        found.add(normalize_language(tag.strip()))
    for tag in re.findall(r"[\[【(（]([^\]】)）]+)[\]】)）]", lower):
        if re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", tag.strip()) or tag.strip().endswith(("语", "文")):
            found.add(normalize_language(tag.strip()))
    return found


def resolve_language(source_path, explicit=None):
    if explicit and explicit != "auto":
        code = normalize_language(explicit)
        return {"code": code, "locale": PROFILES[code]["locale"], "source": "explicit"}
    parts = [p for p in str(source_path).replace("\\", "/").rstrip("/").split("/") if p]
    name = parts[-1] if parts else ""
    codes = _tags(name)
    origin = "folder"
    # Allow a dedicated language parent directory, not arbitrary ancestor titles.
    if not codes and len(parts) > 1:
        parent = parts[-2].strip("[]【】()（） ")
        try:
            codes = {normalize_language(parent)}
            origin = "language_parent"
        except ValueError:
            # A dedicated unsupported language directory is still an explicit tag.
            if parent.endswith(("语", "文")) or re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", parent.casefold()):
                raise ValueError(f"未配置的语言父文件夹: {parent}")
            codes = set()
    if len(codes) > 1:
        raise ValueError(f"文件夹有冲突语言标注: {sorted(codes)}；请明确唯一目标语言")
    code = next(iter(codes)) if codes else "en"
    return {"code": code, "locale": PROFILES[code]["locale"], "source": origin if codes else "default_english"}


def build_cta_config(source_path, explicit=None):
    language = resolve_language(source_path, explicit)
    profile = PROFILES[language["code"]]
    return {"language": language["code"], "locale": profile["locale"],
            "detected_from": language["source"], "text": profile["text"],
            "lines": list(profile["lines"]), "emphasis": profile["emphasis"],
            "voice_locale": profile["locale"], "voice_style": "energetic_male",
            "start_seconds": 0.5, "voice_status": "pending", "fontfile": None,
            "voice_request": {"text": profile["text"], "locale": profile["locale"],
                              "style": "energetic_male", "review_required": True}}


def validate_voiceover(cta, voiceover_path, declared_language):
    if not voiceover_path or not Path(voiceover_path).is_file():
        raise ValueError("同语种CTA口播尚未就绪，禁止使用英语或静音替代")
    if not declared_language:
        raise ValueError("必须声明并核实口播语种；文件存在不代表语种正确")
    if normalize_language(declared_language) != cta["language"]:
        raise ValueError("CTA文字与口播语言不一致，禁止混用母版")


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
    raise ValueError(f"缺少{cta['language']}字体，请在CTA配置指定fontfile；禁止缺字回退")


def _escape(text):
    return str(text).replace("\\", "/").replace(":", r"\:").replace("'", "’").replace("%", r"\%")


def cta_video_filter(cta, cta_y=700, add_text=True):
    filters = ["scale=720:1280:force_original_aspect_ratio=increase", "crop=720:1280", "setsar=1", "fps=30", "format=yuv420p"]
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
            raise ValueError("CTA文本过长，先调整本地化换行，不允许缩成不可读小字")
        y = center_y + (index - (len(lines) - 1) / 2) * 60
        filters.append(f"drawtext=fontfile='{_escape(font_path)}':text='{_escape(line)}':"
                       f"expansion=none:text_shaping=1:fontsize={size}:fontcolor={'yellow' if emphasized else 'white'}:"
                       f"borderw=3:bordercolor=black:x=130+(460-text_w)/2:y={y:.0f}:"
                       f"enable='gte(t,{float(cta.get('start_seconds', 0.5))})'")
    return ",".join(filters)
