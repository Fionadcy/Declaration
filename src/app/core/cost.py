"""模型与 OCR 调用日志。写入本地 JSONL，用于成本/调用面板，不落业务库。"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

from ..config import settings

LOG_PATH = settings.data_dir / "logs" / "calls.jsonl"
_LOCK = threading.Lock()


def record_call(
    *,
    kind: str,
    model: str = "",
    node: str = "",
    prompt_version: str = "",
    latency_ms: int = 0,
    cached: bool = False,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    ok: bool = True,
    error: str = "",
    pages: int = 0,
) -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "model": model,
        "node": node,
        "prompt_version": prompt_version,
        "latency_ms": int(latency_ms),
        "cached": bool(cached),
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "ok": bool(ok),
        "error": (error or "")[:300],
        "pages": int(pages or 0),
    }
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_calls(limit: int = 1000) -> list[dict[str, Any]]:
    if not LOG_PATH.exists():
        return []
    try:
        lines = LOG_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def summarize(limit: int = 1000) -> dict[str, Any]:
    calls = read_calls(limit)
    live = [item for item in calls if not item.get("cached")]
    cached = [item for item in calls if item.get("cached")]
    tokens = sum(
        int(item.get("prompt_tokens", 0)) + int(item.get("completion_tokens", 0))
        for item in calls
    )
    latencies = [int(item.get("latency_ms", 0)) for item in live]
    by_kind: dict[str, int] = {}
    by_model: dict[str, int] = {}
    for item in calls:
        by_kind[item.get("kind", "unknown")] = by_kind.get(item.get("kind", "unknown"), 0) + 1
        if item.get("model"):
            by_model[item["model"]] = by_model.get(item["model"], 0) + 1
    return {
        "total": len(calls),
        "live": len(live),
        "cached": len(cached),
        "failed": sum(1 for item in calls if not item.get("ok", True)),
        "tokens": tokens,
        "avg_latency_ms": int(sum(latencies) / len(latencies)) if latencies else 0,
        "by_kind": by_kind,
        "by_model": by_model,
        "recent": list(reversed(calls[-40:])),
    }
