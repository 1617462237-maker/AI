#!/usr/bin/env python3
"""记忆写入硬校验器（check_memory.py）

在记忆条目写入前/后做确定性检查，不依赖模型判断。校验不通过即退出码 1，
调用方必须停下修复，不得静默写入。

用法：
  python3 check_memory.py --memory-dir <记忆目录> [--memo <长期备忘文件>] \
                          [--max-chars 3000] [--rules <规则JSON>] [--json]
  python3 check_memory.py --selftest

退出码：0 = 全部通过；1 = 存在必须修复的错误；2 = 输入问题（目录不存在等）
"""

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime

DEFAULT_MAX_CHARS = 3000

DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
ENTRY_RE = re.compile(r"^\s*[-*]\s+(.*)$")
ENTRY_DATE_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2})\]")

ID_WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
ID_CHECK_CHARS = "10X98765432"

RE_ID = re.compile(r"(?<![0-9A-Za-z_])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])")
RE_CARD = re.compile(r"(?<![0-9A-Za-z_])\d{16,19}(?![0-9A-Za-z])")
RE_PHONE = re.compile(r"(?<![0-9A-Za-z_])1[3-9]\d{9}(?![0-9A-Za-z])")
RE_SECRET = re.compile(r"(密码|口令|password|passwd|secret|api[_-]?key)\s*[:：=]\s*\S{4,}", re.IGNORECASE)
RE_OTP = re.compile(r"验证码\s*[:：]?\s*\d{4,8}")
PLACEHOLDER_RE = re.compile(r"(TODO|待补充|待填写|XXXX|xxx待)")


def _luhn_ok(digits):
    """银行卡 Luhn 校验：用于过滤长数字 ID（如 skill_2097...）造成的误报。"""
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def _id_checksum_ok(value):
    """身份证校验位校验：格式像但校验位不符时降级为警告，避免误报。"""
    try:
        total = sum(int(value[i]) * ID_WEIGHTS[i] for i in range(17))
        return ID_CHECK_CHARS[total % 11] == value[17].upper()
    except (ValueError, IndexError):
        return False


def scan_sensitive(text):
    """扫描敏感信息，返回 [(类别, 级别, 片段)]；级别为 error / warning。"""
    hits = []
    for m in RE_ID.finditer(text):
        val = m.group()
        hits.append(("身份证号", "error" if _id_checksum_ok(val) else "warning", val))
    for m in RE_CARD.finditer(text):
        val = m.group()
        if _luhn_ok(val):
            hits.append(("银行卡号", "error", val))
    for m in RE_PHONE.finditer(text):
        hits.append(("手机号", "error", m.group()))
    for m in RE_SECRET.finditer(text):
        hits.append(("密码/密钥", "error", m.group()[:20]))
    for m in RE_OTP.finditer(text):
        hits.append(("验证码", "error", m.group()))
    return hits


class Result:
    """检查结果收集器。注意：fail()/warn() 必须返回 1，否则计数恒为 0。"""

    def __init__(self):
        self.errors = 0
        self.warnings = 0
        self.details = []

    def fail(self, rule, msg):
        self.errors += 1
        self.details.append({"rule": rule, "level": "error", "message": msg})
        print(f"  ❌ [{rule}] {msg}")
        return 1

    def warn(self, rule, msg):
        self.warnings += 1
        self.details.append({"rule": rule, "level": "warning", "message": msg})
        print(f"  ⚠️ [{rule}] {msg}")
        return 1

    def ok(self, rule, msg):
        self.details.append({"rule": rule, "level": "ok", "message": msg})
        print(f"  ✅ [{rule}] {msg}")


def _norm(text):
    """归一化：去空白与标点，用于查重比对。"""
    return re.sub(r"[\s\W_]+", "", str(text)).lower()


def load_memory(memory_dir):
    """返回 (files, entries)；entries 为 dict(file, line_no, raw, date)。"""
    files, entries = [], []
    if not os.path.isdir(memory_dir):
        return files, entries
    for name in sorted(os.listdir(memory_dir)):
        path = os.path.join(memory_dir, name)
        if not os.path.isfile(path) or not name.endswith(".md"):
            continue
        files.append(name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    m = ENTRY_RE.match(line)
                    if m and m.group(1).strip():
                        dm = ENTRY_DATE_RE.search(m.group(1))
                        entries.append({
                            "file": name,
                            "line": i,
                            "raw": m.group(1).strip(),
                            "date": dm.group(1) if dm else None,
                        })
        except OSError:
            continue
    return files, entries


def check_memory(memory_dir, memo_path=None, max_chars=DEFAULT_MAX_CHARS, rules_path=None):
    r = Result()

    if not os.path.isdir(memory_dir):
        print(f"❌ 记忆目录不存在：{memory_dir}")
        return r, 2

    files, entries = load_memory(memory_dir)
    print(f"扫描目录：{memory_dir}（{len(files)} 个文件 / {len(entries)} 条记忆）")

    # R1 条目日期与文件名一致
    bad_dates, undated = [], []
    for e in entries:
        fm = DATE_FILE_RE.match(e["file"])
        if not e["date"]:
            undated.append(e)
            continue
        if fm and e["date"] != fm.group(1):
            bad_dates.append(e)
    if bad_dates:
        sample = "；".join(f"{x['file']}:{x['line']}" for x in bad_dates[:3])
        r.fail("R1-日期一致性", f"{len(bad_dates)} 条记忆的日期与所属日志文件名不符：{sample}")
    else:
        r.ok("R1-日期一致性", "所有带日期的条目与文件名一致")
    if undated:
        r.warn("R1b-无日期条目", f"{len(undated)} 条记忆没有 [YYYY-MM-DD] 标记（回忆时无法给出处，建议补）")

    # R2 长期备忘容量
    if memo_path and os.path.isfile(memo_path):
        with open(memo_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        n = len(content)
        if n > max_chars:
            r.fail("R2-容量红线", f"{os.path.basename(memo_path)} 长度 {n} 字符，超出上限 {max_chars}，需先合并压缩")
        else:
            r.ok("R2-容量红线", f"{os.path.basename(memo_path)} 占用 {n}/{max_chars} 字符（{n / max_chars:.0%}）")
        ph = PLACEHOLDER_RE.findall(content)
        if ph:
            r.warn("R2b-占位符残留", f"长期备忘中仍有占位符：{'、'.join(sorted(set(ph))[:5])}")

    # R3 重复条目（同文件内完全重复 = error；前缀近似 = warning）
    exact, near = [], []
    by_file = {}
    for e in entries:
        by_file.setdefault(e["file"], []).append(e)
    for fname, items in by_file.items():
        seen = {}
        for e in items:
            key = _norm(e["raw"])
            if not key:
                continue
            if key in seen:
                exact.append((fname, seen[key], e))
            else:
                seen[key] = e
        # 近似：归一化后前 24 字符相同
        prefix_map = {}
        for e in items:
            key = _norm(e["raw"])
            if len(key) < 24:
                continue
            prefix_map.setdefault((fname, key[:24]), []).append(e)
        for (_, _p), group in prefix_map.items():
            if len(group) >= 2:
                keys = {_norm(x["raw"]) for x in group}
                if len(keys) == len(group):  # 完全重复已在上面统计
                    near.append((fname, group))
    if exact:
        sample = "；".join(f"{f}:{a['line']}≡{b['line']}" for f, a, b in exact[:3])
        r.fail("R3-完全重复", f"{len(exact)} 组完全重复条目：{sample}")
    else:
        r.ok("R3-完全重复", "无完全重复条目")
    if near:
        r.warn("R3b-近似重复", f"{len(near)} 组高度相似的条目，建议合并")

    # R4 敏感信息（含 Luhn / 身份证校验位，避免长数字 ID 误报）
    err_hits, warn_hits = [], []
    for e in entries:
        for label, level, _val in scan_sensitive(e["raw"]):
            target = err_hits if level == "error" else warn_hits
            target.append((e["file"], e["line"], label))
    if err_hits:
        sample = "；".join(f"{f}:{ln}（{lb}）" for f, ln, lb in err_hits[:3])
        r.fail("R4-敏感信息", f"{len(err_hits)} 条记忆命中敏感信息：{sample} —— 必须删除或脱敏")
    else:
        r.ok("R4-敏感信息", "未发现证件号/银行卡/手机号/密码等敏感信息")
    if warn_hits:
        sample = "；".join(f"{f}:{ln}（{lb}）" for f, ln, lb in warn_hits[:3])
        r.warn("R4b-疑似敏感", f"{len(warn_hits)} 条疑似（格式相符但校验位不符）：{sample} —— 请人工确认")

    # R5 蒸馏规则证据链
    if rules_path:
        if not os.path.isfile(rules_path):
            r.fail("R5-证据链", f"规则文件不存在：{rules_path}")
        else:
            with open(rules_path, "r", encoding="utf-8") as fh:
                rules = json.load(fh)
            rule_list = rules.get("rules", rules if isinstance(rules, list) else [])
            real_dates = {e["date"] for e in entries if e["date"]}
            real_dates |= {DATE_FILE_RE.match(f).group(1) for f in files if DATE_FILE_RE.match(f)}
            bad = []
            for idx, rule in enumerate(rule_list, 1):
                ev = rule.get("evidence", [])
                dates = [x.get("date") if isinstance(x, dict) else str(x) for x in ev]
                if len(dates) < 3:
                    bad.append(f"规则{idx} 证据仅 {len(dates)} 条（需 ≥3）")
                missing = [d for d in dates if d not in real_dates]
                if missing:
                    bad.append(f"规则{idx} 证据日期不存在于记忆目录：{'、'.join(missing[:3])}")
            if bad:
                r.fail("R5-证据链", "；".join(bad[:4]))
            else:
                r.ok("R5-证据链", f"{len(rule_list)} 条规则证据链完整（每条 ≥3 条真实日志）")

    return r, (1 if r.errors else 0)


# ---------------- 自测 ----------------

GOOD_LOG = """# 2026-10-01 工作日志

- [2026-10-01] 用户偏好：报表一律输出 xlsx 而非 csv ｜ 来源：用户口述 ｜ #偏好
- [2026-10-01] 项目约定：所有交付物存放到 outputs/ 目录 ｜ 来源：用户口述 ｜ #约定
- [2026-10-01] 已发布技能 smart-memory-agent（skillId skill_2097588307193368576）｜ 来源：实测 ｜ #发布
- [2026-10-01] 素材时间戳 1788943338128 对应 9 月上旬 ｜ 来源：实测 ｜ #排查
"""

GOOD_MEMO = """# 项目长期备忘

## 用户偏好
- [2026-10-01] 报表默认 xlsx ｜ 来源：用户口述 ｜ #偏好
"""

BAD_LOG = """- [2026-09-30] 日期与文件名不符的条目 ｜ #错误
- 没有日期标记的条目
- [2026-10-01] 重复条目内容 ｜ #重复
- [2026-10-01] 重复条目内容 ｜ #重复
- [2026-10-01] 用户身份证 110101199003071233 ｜ #隐私
- [2026-10-01] 卡号 4111111111111111 ｜ #隐私
- [2026-10-01] 手机号 13800138000 ｜ #隐私
"""


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def selftest():
    print("=" * 62)
    print("自测 1：合规记忆应全部通过（期望 errors=0）")
    print("=" * 62)
    with tempfile.TemporaryDirectory() as tmp:
        mem = os.path.join(tmp, "memory")
        _write(os.path.join(mem, "2026-10-01.md"), GOOD_LOG)
        memo = os.path.join(mem, "MEMORY.md")
        _write(memo, GOOD_MEMO)
        rules = os.path.join(tmp, "rules.json")
        _write(rules, json.dumps({"rules": [{
            "rule": "报表默认输出 xlsx",
            "evidence": [{"date": "2026-10-01", "snippet": "报表一律输出 xlsx"},
                         {"date": "2026-10-01", "snippet": "报表默认 xlsx"},
                         {"date": "2026-10-01", "snippet": "xlsx 优先"}],
        }]}, ensure_ascii=False))
        r1, code1 = check_memory(mem, memo, DEFAULT_MAX_CHARS, rules)
    assert r1.errors == 0, f"合规用例不应有错误，实际 {r1.errors}"
    assert code1 == 0, f"合规用例退出码应为 0，实际 {code1}"
    fp = [d for d in r1.details if d["rule"].startswith("R4") and d["level"] != "ok"]
    assert not fp, f"误报回归失败（长数字 ID / 时间戳被当成敏感信息）：{fp}"

    print()
    print("=" * 62)
    print("自测 2：埋错记忆应被拦截（期望 6 类错误全部命中）")
    print("=" * 62)
    with tempfile.TemporaryDirectory() as tmp:
        mem = os.path.join(tmp, "memory")
        _write(os.path.join(mem, "2026-10-01.md"), BAD_LOG)
        memo = os.path.join(mem, "MEMORY.md")
        _write(memo, "# 备忘\n" + "x" * 3200)
        rules = os.path.join(tmp, "rules.json")
        _write(rules, json.dumps({"rules": [{
            "rule": "证据不足的规则",
            "evidence": [{"date": "2026-10-01", "snippet": "a"},
                         {"date": "1999-01-01", "snippet": "不存在的日期"}],
        }]}, ensure_ascii=False))
        r2, code2 = check_memory(mem, memo, DEFAULT_MAX_CHARS, rules)
    hit = {d["rule"] for d in r2.details if d["level"] == "error"}
    expected = {"R1-日期一致性", "R2-容量红线", "R3-完全重复", "R4-敏感信息", "R5-证据链"}
    missing = expected - hit
    assert not missing, f"埋错用例未被拦截：{missing}"
    assert code2 == 1, f"埋错用例退出码应为 1，实际 {code2}"

    print()
    print("=" * 62)
    print("自测 3：敏感信息规则精度（防误报 / 防漏报）")
    print("=" * 62)
    assert not scan_sensitive("已发布技能 skillId skill_2097588307193368576"), "长数字 ID 不应命中（实测误报，已修）"
    assert not scan_sensitive("时间戳 1788943338128 对应 9 月"), "13 位时间戳不应命中"
    assert not scan_sensitive("订单号 202610010000000012345 已完成"), "非 Luhn 长数字不应命中"
    assert any(h[0] == "银行卡号" for h in scan_sensitive("卡号 4111111111111111")), "Luhn 合法卡号应命中"
    assert any(h[0] == "手机号" for h in scan_sensitive("电话 13800138000")), "手机号应命中"
    id_ok = scan_sensitive("身份证 110101199003071233")
    assert any(h[0] == "身份证号" and h[1] == "error" for h in id_ok), "校验位正确的身份证应判 error"
    id_bad = scan_sensitive("身份证 110101199003071234")
    assert any(h[0] == "身份证号" and h[1] == "warning" for h in id_bad), "校验位不符的应降级为 warning"
    print("  ✅ 4 类误报样本全部放行；3 类真值（卡号/手机号/身份证）全部命中")
    print("  ✅ 身份证校验位不符时降级为 warning，不误判为确证")

    print()
    print("=" * 62)
    print(f"✅ 自测全部通过：合规用例 0 错；埋错用例命中 {len(hit)}/{len(expected)} 类，退出码 {code2}")
    print("=" * 62)
    return 0


def main():
    ap = argparse.ArgumentParser(description="记忆写入硬校验器")
    ap.add_argument("--memory-dir", help="记忆目录（含 YYYY-MM-DD.md 日志）")
    ap.add_argument("--memo", help="长期备忘文件路径（可选）")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="长期备忘长度上限")
    ap.add_argument("--rules", help="蒸馏规则 JSON（校验证据链）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    ap.add_argument("--selftest", action="store_true", help="运行内置自测")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not args.memory_dir:
        print("用法：check_memory.py --memory-dir <目录> [--memo <文件>] [--rules <规则JSON>]")
        print("      check_memory.py --selftest")
        return 2

    r, code = check_memory(args.memory_dir, args.memo, args.max_chars, args.rules)

    if args.json:
        print(json.dumps({
            "errors": r.errors,
            "warnings": r.warnings,
            "exit_code": code,
            "details": r.details,
            "checked_at": datetime.now().isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=2))
    print()
    print(f"结果：错误 {r.errors} / 警告 {r.warnings} → {'通过 ✅' if code == 0 else '需修复 ❌'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
