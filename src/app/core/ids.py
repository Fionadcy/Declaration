"""ID、哈希与规范化 JSON 工具。"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any


def new_id(prefix: str) -> str:
    """生成带前缀的短 ID，例如 app_3f2a..."""
    return f"{prefix}_{uuid.uuid4().hex}"


def stable_doubt_id(
    rule_id: str,
    doc_type: str,
    field: str,
    normalized_value: str,
) -> str:
    """疑点稳定 ID：同一规则、同一字段、同一归一化值跨运行保持一致。"""
    payload = "|".join(
        [
            (rule_id or "").strip(),
            (doc_type or "").strip(),
            (field or "").strip(),
            (normalized_value or "").strip(),
        ]
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    """稳定序列化：用于 PlanHash、缓存键和测试断言。"""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def content_key(*parts: Any) -> str:
    """把任意输入序列化为 sha256 缓存键。"""
    return hashlib.sha256(canonical_json(list(parts)).encode("utf-8")).hexdigest()
