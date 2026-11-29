"""录制回放缓存。键是完整四元组：输入哈希 + 规则版本 + 提示词版本 + 模型名。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..config import settings
from ..core.ids import canonical_json, content_key


class ReplayMissError(RuntimeError):
    """replay 模式下找不到录制结果。"""


def make_key(*parts: Any) -> str:
    return content_key(*parts)


def _path(kind: str, key: str) -> Path:
    base = {
        "llm": settings.llm_cache_dir,
        "ocr": settings.ocr_cache_dir,
        "vlm": settings.vlm_cache_dir,
    }[kind]
    return base / f"{key}.json"


def get_cached(kind: str, key: str) -> dict[str, Any] | None:
    path = _path(kind, key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def put_cached(kind: str, key: str, payload: dict[str, Any]) -> None:
    path = _path(kind, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(payload), encoding="utf-8")
