"""字段归一化。所有函数是纯函数，便于单元测试与跨材料比对。"""

from __future__ import annotations

import re
from datetime import date, datetime

_WS = re.compile(r"[\s　]+")
_DATE_PATTERNS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%Y年%m月%d日",
    "%Y年%m月",
    "%Y-%m",
)


def normalize_name(value: str | None) -> str:
    if not value:
        return ""
    text = _WS.sub("", str(value))
    return text.replace("·", "").replace("•", "").replace(".", "")


def normalize_id(value: str | None) -> str:
    if not value:
        return ""
    return _WS.sub("", str(value)).upper().replace("-", "").replace("—", "")


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return _WS.sub(" ", str(value)).strip()


_DATE_RE = re.compile(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*(?:[月./-]\s*(\d{1,2})\s*日?)?")


def parse_date(value: str | None) -> date | None:
    """支持单日期与日期范围（取第一个日期，例如身份证有效期）。"""
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    match = _DATE_RE.search(text)
    if not match:
        return None
    year, month, day = match.group(1), match.group(2), match.group(3)
    try:
        return date(int(year), int(month), int(day or 1))
    except ValueError:
        return None


def normalize_date(value: str | None) -> str:
    parsed = parse_date(value)
    return parsed.isoformat() if parsed else ""


_ORG_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "集团有限公司",
    "有限公司",
    "集团公司",
    "集团",
    "公司",
)
_BRACKETED = re.compile(r"[（(].*?[）)]")


def normalize_org(value: str | None, aliases: dict[str, str] | None = None) -> str:
    if not value:
        return ""
    text = _WS.sub("", str(value))
    if aliases:
        for alias, canonical in aliases.items():
            if alias and alias in text:
                text = text.replace(alias, canonical)
    text = _BRACKETED.sub("", text)
    for suffix in _ORG_SUFFIXES:
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    return text.strip("、，,。.;；")


def normalize_amount_number(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value)
    text = re.sub(r"[￥¥,，\s元圆]", "", text)
    try:
        return float(text)
    except ValueError:
        return None


_CN_DIGITS = {
    "零": 0,
    "壹": 1,
    "贰": 2,
    "叁": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "两": 2,
}
_CN_UNITS = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}
_CN_SECTIONS = {"万": 10_000, "亿": 100_000_000}


def chinese_amount_to_number(value: str | None) -> float | None:
    """支持“叁万元整”“壹万贰仟元整”等常见大写金额。"""
    if not value:
        return None
    text = _WS.sub("", str(value))
    if not text:
        return None
    text = text.replace("人民币", "").replace("整", "").replace("正", "")
    text = text.replace("元", "").replace("圆", "")
    if not any(ch in text for ch in _CN_DIGITS) and not re.search(r"\d", text):
        return None
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)

    total = 0
    section = 0
    number = 0
    for char in text:
        if char in _CN_DIGITS:
            number = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            section += (number or 1) * _CN_UNITS[char]
            number = 0
        elif char in _CN_SECTIONS:
            section += number
            total += section * _CN_SECTIONS[char]
            section = 0
            number = 0
        elif char == "角":
            section += number / 10
            number = 0
        elif char == "分":
            section += number / 100
            number = 0
        else:
            return None
    total += section + number
    return float(total) if total else None


def amount_case_match(cn_value: str | None, number_value: str | None) -> bool | None:
    cn = chinese_amount_to_number(cn_value)
    num = normalize_amount_number(number_value)
    if cn is None or num is None:
        return None
    return abs(cn - num) < 0.01


def id_checksum_valid(value: str | None) -> bool:
    text = normalize_id(value)
    if len(text) != 18:
        return False
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check_map = "10X98765432"
    if not text[:17].isdigit():
        return False
    total = sum(int(ch) * weight for ch, weight in zip(text[:17], weights))
    return check_map[total % 11] == text[17]


def birth_date_from_id(value: str | None) -> date | None:
    text = normalize_id(value)
    if len(text) != 18 or not text[6:14].isdigit():
        return None
    try:
        return date(int(text[6:10]), int(text[10:12]), int(text[12:14]))
    except ValueError:
        return None


def luhn_check(value: str | None) -> bool:
    if not value:
        return False
    digits = [int(ch) for ch in str(value) if ch.isdigit()]
    if len(digits) < 12:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def similarity(left: str, right: str) -> float:
    import difflib

    return difflib.SequenceMatcher(None, left or "", right or "").ratio()


def age_at(birth: date | None, as_of: date) -> int | None:
    if birth is None:
        return None
    years = as_of.year - birth.year
    if (as_of.month, as_of.day) < (birth.month, birth.day):
        years -= 1
    return years


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month) + (1 if end.day >= start.day else 0)


def ensure_date(value: str | date | None) -> date | None:
    if isinstance(value, date):
        return value
    return parse_date(value)


def parse_datetime(value: str | None) -> datetime | None:
    parsed = parse_date(value)
    return datetime(parsed.year, parsed.month, parsed.day) if parsed else None
