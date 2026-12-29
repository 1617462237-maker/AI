#!/usr/bin/env python3
"""
naming.py -- 视频裂变衍生的命名规范（唯一来源，供其他脚本 import）

用户 2026-12-10 定：文件名和文件夹名里，该是空格的地方就用空格，
不用下划线或其他符号替代。

规则（normalize_name）:
  1. 下划线一律还原成空格
  2. Windows 非法字符 \\ / : * ? " < > | 换成空格（不引入其他替代符号）
  3. 连续空白压成一个空格，去首尾空白
  4. 去掉结尾的点和空格（Windows 会静默截断）

apply_manifest: 改名后把 fission_manifest.json 里的 output 路径同步成新名，
避免清单与实际文件对不上。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

MANIFEST = "fission_manifest.json"
# 2026-12-18 用户定: 原视频自带的前缀段（如 f-145601），每个视频不同，必须原样保留
PREFIX_RE = re.compile(r"^(f-\d+)-")
NAME_PREFIX = ""  # 兼容旧引用；不再写死，实际前缀从源文件名提取

_ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')
_SPACES = re.compile(r"\s+")


def normalize_name(text: str, fallback: str = "未命名") -> str:
    """统一命名规范：该是空格的地方就用空格，不用符号替代。"""
    s = text.replace("_", " ")
    s = _ILLEGAL_CHARS.sub(" ", s)
    s = _SPACES.sub(" ", s).strip()
    s = s.rstrip(". ")
    return s or fallback


def normalize_filename(filename: str) -> str:
    """规范化整个文件名，保留扩展名。"""
    p = Path(filename)
    return normalize_name(p.stem) + p.suffix


# ---------------------------------------------------------------- 文件名结构
# 2026-12-14 用户定版格式（v2.12）:
#   类型-手法-剧名-日期-缩写-序号-国内/国外.mp4（地区段可空）
#   例: 视频裂变衍生-加速+抽帧+音频重构-Stop Pretending停止伪装，这个男人是我的-261214-SYY-19.mp4
#   - 类型 + 缩写 来自 --variant-tag "视频裂变衍生-SYY"（按第一个 - 拆开，类型放最前、缩写放日期后）
#   - 手法段是实际抽中的组合，可为空(--no-effect-tag)
#   - 日期段 --date-tag，可为空
# 旧格式（2026-12-14 前，仅保留解析能力）: 剧名-日期-类型-缩写-手法-序号.mp4
# 2026-12-29 视频裂变01 分支风格（--name-style fprefix）:
#   {类型}-{剧名}-{日期}裂变-syy-序号[-国内/国外].mp4
#   例: 原片-我的花瓶救了埃及法老-My Old Vase Summoned an Ancient Pharaoh-261228裂变-syy-01.mp4
#   - 保留段从源文件名自动提取（类型 + 剧名，剥掉尾部日期/上传人/地区/编号等元数据）
#   - 源名自带的 f-<数字> 前缀只用于判定原片源，不再写进成片名（用户 2026-12-29 定）
#   - 旧写法 f-195361-… 仍可解析（存量批次不改名）
EFFECT_SHORT = ("锐化", "缩放", "加速", "抽帧", "掐头去尾", "调色", "噪点", "音频重构", "钩子")
_VARIANT_HEADS = ("视频裂变衍生", "爆款衍生")
_DATE_RE = re.compile(r"^\d{6}$")
# 尾部元数据段：从源文件名末尾向前剥，直到遇到第一个非元数据段
# 2026-12-29 视频裂变01 补：自家成片名尾部的「6位日期+裂变」「syy/小写代号」
# 「D13 这类单字母+数字」「02 (2) 序号+副本号」都要能剥掉
_META_SEG_RE = re.compile(
    r"^(?:\(\d+\)|\[\d+\]|\d{6,8}|\d{6}裂变|\d{2}\.\d{2}[A-Za-z]?|EP\d+|"
    r"[A-Z]{2,4}\d*|[A-Z]\d{2,3}|[a-z]{2,4}|国内|国外|泰语|印尼语|原配音|配音|原片配音|"
    r"\d+(?:\.\d+)?倍速|\d+ \(\d+\)|\d+)$"
)
_FPREFIX_DATE_RE = re.compile(r"-(?P<date>\d{6})裂变-(?P<syy>[A-Za-z]+)$")


def extract_prefix(filename: str) -> str:
    """从源文件名提取原视频自带的 f-<数字> 前缀（如 f-145601），没有则空串。"""
    stem = Path(filename).stem
    m = PREFIX_RE.match(stem)
    return m.group(1) if m else ""


def strip_prefix(stem: str) -> str:
    """从 stem 头部剥掉 f-<数字>- 前缀。"""
    return PREFIX_RE.sub("", stem, count=1)


def strip_keep_prefix(text: str) -> str:
    """去掉保留段里的 f-<数字> 前缀（2026-12-29 视频裂变01 分支口径）。

    覆盖两种形态：纯前缀串 "f-193802" 和带后续段的 "f-193802-原片-剧名"。
    """
    if not text:
        return text
    return re.sub(r"^f-\d+(?:-|$)", "", text, count=1)


def extract_keep_prefix(filename: str) -> str:
    """提取 fprefix 风格要保留的源名前段：类型 + 剧名（不含 f-编号）。

    2026-12-29 起（视频裂变01 分支）：f-<数字> 只用于判定「这是原片源」，
    不再写进成片名。
    从末尾向前剥掉元数据段（6/8位日期、上传人缩写、国内/国外、EP、编号等），
    保留第一段非元数据为止。没有 f-<数字> 前缀时返回空串。
    """
    stem = Path(filename).stem
    stem = re.sub(r"_\d{8}$", "", stem)
    if not PREFIX_RE.match(stem):
        return ""
    stem = strip_keep_prefix(stem)
    parts = [p.strip() for p in stem.split("-") if p.strip()]
    cut = len(parts)
    while cut > 2 and _META_SEG_RE.fullmatch(parts[cut - 1]):
        cut -= 1
    keep = strip_type_segment("-".join(parts[:cut]))
    return normalize_name(keep_cn_drama(keep))


# 2026-12-29 用户定：保留段只留中文剧名，前面的类型段一律不要
_TYPE_SEG_RE = re.compile(r"^(?:原片|短切|标题|切片（[^）]*）|切片|长切|混剪)$")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def strip_type_segment(text: str) -> str:
    """去掉保留段最前面的类型段（原片/短切/标题/切片（xxx）…）。

    例：切片（结构）-玫瑰与子弹 -> 玫瑰与子弹
    """
    parts = [p for p in text.split("-") if p.strip()]
    if len(parts) > 1 and _TYPE_SEG_RE.match(parts[0].strip()):
        return "-".join(parts[1:])
    return text


def keep_cn_drama(text: str) -> str:
    """只留中文剧名段：遇到第一个不含中文的纯外文段就截断。

    例：玫瑰与子弹-I Married the Mafia Boss to Escape -> 玫瑰与子弹
    没有中文时原样返回（如 drama / 印尼素材1217）。
    """
    parts = [p for p in text.split("-") if p.strip()]
    out: list[str] = []
    for p in parts:
        if out and not _CJK_RE.search(p):
            break
        out.append(p)
    return "-".join(out) or text


def build_fprefix_stem(keep: str, date_tag: str, idx: int = 1,
                       region: str = "", syy: str = "syy") -> str:
    """按 2026-12-28 fprefix 风格拼文件名（不含扩展名）。

    {keep}-{date_tag}裂变-{syy}-{idx:02d}[-region]
    """
    parts = [keep, f"{date_tag}裂变-{syy}", f"{idx:02d}"]
    if region:
        parts.append(region)
    return "-".join(parts)


def split_variant(variant_tag: str) -> tuple[str, str]:
    """拆分 variant_tag: '视频裂变衍生-SYY' -> ('视频裂变衍生', 'SYY')。没 - 时后半为空。"""
    if "-" in variant_tag:
        a, b = variant_tag.split("-", 1)
        return a, b
    return variant_tag, ""


def is_effect_tag(text: str) -> bool:
    """是否合法的手法组合段（全部由已知手法短名用 + 连接）。"""
    return bool(text) and all(t in EFFECT_SHORT for t in text.split("+"))


def build_stem(drama: str, date_tag: str, variant_tag: str,
               effect_tag: str = "", idx: int = 1, region: str = "",
               prefix: str | None = None) -> str:
    """按 v2.17 格式拼文件名: f-145601-类型-手法-剧名-日期-缩写-序号[-国内/国外]。

    prefix 需显式传入原视频自带的前缀（如 f-145601）；None/空串表示不加。
    """
    head, tail = split_variant(variant_tag)
    pre = prefix or ""
    parts = ([pre] if pre else []) + [head]
    if effect_tag:
        parts.append(effect_tag)
    parts.append(drama)
    if date_tag:
        parts.append(date_tag)
    if tail:
        parts.append(tail)
    parts.append(f"{idx:02d}")
    if region:
        parts.append(region)
    return "-".join(parts)


def is_new_style(stem: str) -> bool:
    """文件名是否新格式（前缀 f-145601 之后以 视频裂变衍生/爆款衍生 开头）。"""
    rest = strip_prefix(stem)
    return rest.split("-", 1)[0] in _VARIANT_HEADS


def parse_stem(stem: str) -> dict | None:
    """解析文件名（不含扩展名），新旧两种格式都认。

    返回 {style, drama, date, effect, head, tail, idx}；解析失败返回 None。
    style='new' 为 v2.11 格式，'old' 为旧格式。
    """
    m = re.match(r"^(?P<body>.+)-(?P<idx>\d+)(?:-(?P<region>[^\d\-]+))?$", stem)
    if not m:
        return None
    body, idx, region = m.group("body"), int(m.group("idx")), m.group("region") or ""

    prefix = ""
    pm = PREFIX_RE.match(body)
    if pm:
        prefix = pm.group(1)
        body = body[pm.end():]

    # fprefix 风格: 新写法 {类型}-{剧名}-{日期}裂变-syy-序号[-地区]（无 f-编号）
    #               旧写法 {f-前缀}-… 仍能解析（存量批次）
    fpm = _FPREFIX_DATE_RE.search(body)
    if fpm:
        keep = body[:fpm.start()].rstrip("-")
        if keep:
            full_keep = (prefix + "-" + keep) if prefix else keep
            return {"style": "fprefix", "keep": full_keep, "drama": full_keep,
                    "date": fpm.group("date"), "syy": fpm.group("syy"),
                    "effect": "", "head": "", "tail": "", "idx": idx,
                    "region": region, "prefix": prefix}

    if is_new_style(stem):
        # 找日期段：优先 “-6位数字-” 形式，没有则看结尾前一段
        tail, date = "", ""
        dm = re.search(r"-(?P<date>\d{6})(?:-(?P<tail>[^-]+))?$", body)
        if dm:
            date = dm.group("date")
            tail = dm.group("tail") or ""
            left = body[:dm.start()]
        else:
            left = body
        # left = head-[effect]-drama
        head, _, rest = left.partition("-")
        effect = ""
        if rest:
            first, sep, remain = rest.partition("-")
            if sep and is_effect_tag(first):
                effect, rest = first, remain
        if not rest:
            return None
        return {"style": "new", "drama": rest, "date": date, "effect": effect,
                "head": head, "tail": tail, "idx": idx, "region": region,
                "prefix": prefix}

    # 旧格式: 剧名-日期-类型-缩写-手法-序号
    dm = re.search(r"-(?P<date>\d{6})-", body)
    if not dm:
        return None
    drama = body[:dm.start()]
    mid = body[dm.end():]
    if not drama or not mid:
        return None
    return {"style": "old", "drama": drama, "date": dm.group("date"), "effect": "",
            "head": mid, "tail": "", "mid": mid, "idx": idx, "region": region,
            "prefix": prefix}


def apply_manifest(manifest_path: Path, mapping: dict[str, str]) -> int:
    """把改名映射套用到清单里的 output 字段, 返回更新条数。

    mapping: {旧名: 新名}，文件名和文件夹名都适用；按路径分段替换，
    分隔符原样保留（清单里可能是反斜杠或正斜杠）。
    """
    if not manifest_path.exists() or not mapping:
        return 0
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"[警告] 清单无法解析, 跳过同步: {manifest_path}")
        return 0

    def fix(p: str) -> str:
        parts = re.split(r"([\\/])", str(p))
        return "".join(x if x in ("\\", "/") else mapping.get(x, x) for x in parts)

    n = 0
    for records in data.values():
        for r in records:
            if isinstance(r, dict) and "output" in r:
                new = fix(r["output"])
                if new != r["output"]:
                    r["output"] = new
                    n += 1
    if n:
        manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return n
