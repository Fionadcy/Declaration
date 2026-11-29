"""敏感字段掩码。默认掩码，审核员显式请求才返回原文并写审计。"""

from __future__ import annotations

import re
from typing import Any

SENSITIVE_FIELDS = {
    "id_number",
    "bank_card_no",
    "phone",
    "mobile",
    "bank_account",
}

# 需要在嵌套结构里递归掩码的键名
_NESTED_KEYS = {"fields", "items", "data", "results", "evidence", "raw"}


def mask_value(field_name: str, value: Any) -> Any:
    if value in (None, ""):
        return value
    text = str(value)
    if field_name in {"id_number"}:
        if len(text) <= 7:
            return text[:1] + "*" * max(len(text) - 2, 0) + text[-1:]
        return f"{text[:3]}{'*' * (len(text) - 7)}{text[-4:]}"
    if field_name in {"bank_card_no", "bank_account"}:
        if len(text) <= 4:
            return "*" * len(text)
        return f"{'*' * (len(text) - 4)}{text[-4:]}"
    if field_name in {"phone", "mobile"}:
        if len(text) <= 7:
            return "*" * len(text)
        return f"{text[:3]}{'*' * (len(text) - 7)}{text[-4:]}"
    return value


_ID_RE = re.compile(r"\b\d{17}[\dXx]\b")
_BANK_RE = re.compile(r"\b\d{16,19}\b")
_PHONE_RE = re.compile(r"\b1[3-9]\d{9}\b")


def redact_text(text: str | None) -> str:
    """对自由文本中的身份证号、银行卡号、手机号做掩码，用于证据存库与日志。"""
    if not text:
        return ""
    value = _ID_RE.sub(lambda m: mask_value("id_number", m.group(0)), text)
    value = _BANK_RE.sub(lambda m: mask_value("bank_card_no", m.group(0)), value)
    value = _PHONE_RE.sub(lambda m: mask_value("phone", m.group(0)), value)
    return value


def mask_payload(payload: Any) -> Any:
    """递归掩码响应中的敏感字段。不修改原对象。"""
    if isinstance(payload, list):
        return [mask_payload(item) for item in payload]
    if isinstance(payload, dict):
        masked: dict[str, Any] = {}
        for key, value in payload.items():
            if key in SENSITIVE_FIELDS:
                masked[key] = mask_value(key, value)
            elif key in _NESTED_KEYS and isinstance(value, (list, dict)):
                masked[key] = mask_payload(value)
            elif isinstance(value, (list, dict)):
                masked[key] = mask_payload(value)
            else:
                masked[key] = value
        return masked
    return payload
