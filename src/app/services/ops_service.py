"""解析服务状态、缓存统计与连通性探测。"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..config import settings
from ..db.session import get_engine
from ..llm.adapters import get_llm, get_vlm
from ..llm.prompts import PROMPT_VERSION
from ..ocr.adapters import AliyunOCRClient
from ..ocr.preprocess import np_to_png
from ..parsing.pdf import render_page
from ..rules.loader import load_rule_pack

_last_probe: dict[str, Any] | None = None


def _cache_stats(directory: Path) -> dict[str, Any]:
    files = list(directory.glob("*.json")) if directory.exists() else []
    size = sum(item.stat().st_size for item in files if item.exists())
    latest = max((item.stat().st_mtime for item in files), default=None)
    return {
        "files": len(files),
        "size_kb": round(size / 1024, 1),
        "latest": datetime.fromtimestamp(latest, tz=timezone.utc).isoformat() if latest else None,
    }


async def service_status() -> dict[str, Any]:
    db_ok = False
    db_error = ""
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        db_error = str(exc)
    pack = load_rule_pack()
    aliyun_primary = settings.ocr_provider == "aliyun"
    aliyun_card = {
        "key": "aliyun_ocr",
        "name": "阿里云 OCR" + ("（主）" if aliyun_primary else "（备用）"),
        "configured": bool(settings.aliyun_access_key_id),
        "ok": bool(settings.aliyun_access_key_id),
        "primary": aliyun_primary,
        "detail": settings.aliyun_ocr_endpoint,
    }
    qwen_card = {
        "key": "qwen_vl",
        "name": "Qwen-VL" + ("（主 OCR）" if not aliyun_primary else "（备用）"),
        "configured": bool(settings.dashscope_api_key),
        "ok": bool(settings.dashscope_api_key),
        "primary": not aliyun_primary,
        "detail": f"{settings.qwen_vl_model} · DashScope",
    }
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "mode": settings.external_mode.value,
        "ocr_provider": settings.ocr_provider,
        "services": [
            {
                "key": "database",
                "name": "PostgreSQL",
                "configured": True,
                "ok": db_ok,
                "detail": "连接正常" if db_ok else db_error,
            },
            {
                "key": "deepseek",
                "name": "DeepSeek 文本模型",
                "configured": bool(settings.deepseek_api_key),
                "ok": bool(settings.deepseek_api_key),
                "detail": f"{settings.deepseek_model} · {settings.deepseek_base_url}",
            },
            qwen_card if not aliyun_primary else aliyun_card,
            aliyun_card if not aliyun_primary else qwen_card,
        ],
        "cache": {
            "llm": _cache_stats(settings.llm_cache_dir),
            "vlm": _cache_stats(settings.vlm_cache_dir),
            "ocr": _cache_stats(settings.ocr_cache_dir),
        },
        "rules": {"version": pack.get("version", ""), "hash": pack.get("hash", "")[:12], "count": len(pack.get("rules", []))},
        "graph": {"checkpointer": "InMemorySaver", "nodes": 16, "parallel": "Send"},
        "last_probe": _last_probe,
    }


def _short_error(exc: Exception) -> str:
    text = str(exc)
    if "ocrServiceNotOpen" in text:
        return "阿里云 OCR 服务未开通（ocrServiceNotOpen）"
    return text[:180]


async def _probe_db() -> dict[str, Any]:
    started = time.perf_counter()
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"name": "database", "ok": True, "message": "连接正常", "latency_ms": int((time.perf_counter() - started) * 1000)}
    except Exception as exc:  # noqa: BLE001
        return {"name": "database", "ok": False, "message": _short_error(exc), "latency_ms": int((time.perf_counter() - started) * 1000)}


async def _probe_deepseek() -> dict[str, Any]:
    started = time.perf_counter()
    if not settings.deepseek_api_key:
        return {"name": "deepseek", "ok": False, "message": "API key 未配置", "latency_ms": 0}
    try:
        result = await get_llm().complete_json(
            "只输出 JSON：{\"ok\":true}",
            "ping",
            prompt_version=PROMPT_VERSION,
            node="probe",
            max_tokens=20,
            timeout=15,
        )
        return {
            "name": "deepseek",
            "ok": True,
            "message": f"{settings.deepseek_model} 调用成功" + ("（缓存）" if result.cached else ""),
            "latency_ms": result.latency_ms or int((time.perf_counter() - started) * 1000),
            "cached": result.cached,
        }
    except Exception as exc:  # noqa: BLE001
        return {"name": "deepseek", "ok": False, "message": _short_error(exc), "latency_ms": int((time.perf_counter() - started) * 1000)}


async def _probe_ocr() -> dict[str, Any]:
    started = time.perf_counter()
    sample = Path("data/demo/PR-2026-0001/id_card_v1.pdf")
    if not settings.aliyun_access_key_id:
        return {"name": "aliyun_ocr", "ok": False, "message": "AccessKey 未配置", "latency_ms": 0}
    if not sample.exists():
        return {"name": "aliyun_ocr", "ok": False, "message": "缺少样例扫描件", "latency_ms": 0}
    image = render_page(sample.read_bytes(), 0, dpi=150)
    try:
        page = await AliyunOCRClient().recognize(np_to_png(image), page=1)
        return {
            "name": "aliyun_ocr",
            "ok": True,
            "message": f"识别 {len(page.blocks)} 个文字块",
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        return {"name": "aliyun_ocr", "ok": False, "message": _short_error(exc), "latency_ms": int((time.perf_counter() - started) * 1000)}


async def _probe_vlm() -> dict[str, Any]:
    started = time.perf_counter()
    sample = Path("data/demo/PR-2026-0001/id_card_v1.pdf")
    if not settings.dashscope_api_key:
        return {"name": "qwen_vl", "ok": False, "message": "DashScope key 未配置", "latency_ms": 0}
    if not sample.exists():
        return {"name": "qwen_vl", "ok": False, "message": "缺少样例扫描件", "latency_ms": 0}
    image = render_page(sample.read_bytes(), 0, dpi=150)
    try:
        page = await get_vlm().ocr_page(np_to_png(image), page=1, width=image.shape[1], height=image.shape[0])
        return {
            "name": "qwen_vl",
            "ok": True,
            "message": f"识别 {len(page.blocks)} 行" + ("（缓存）" if settings.external_mode.value != "live" else ""),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        return {"name": "qwen_vl", "ok": False, "message": _short_error(exc), "latency_ms": int((time.perf_counter() - started) * 1000)}


async def probe_services() -> dict[str, Any]:
    global _last_probe
    aliyun_primary = settings.ocr_provider == "aliyun"
    checks = [
        ("database", _probe_db()),
        ("deepseek", _probe_deepseek()),
        ("aliyun_ocr" if aliyun_primary else "qwen_vl", _probe_ocr() if aliyun_primary else _probe_vlm()),
        ("qwen_vl" if aliyun_primary else "aliyun_ocr", _probe_vlm() if aliyun_primary else _probe_ocr()),
    ]
    results = []
    for name, coro in checks:
        item = await coro
        item["optional"] = (name == "aliyun_ocr" and not aliyun_primary) or (
            name == "qwen_vl" and aliyun_primary
        )
        results.append(item)
    _last_probe = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "mode": settings.external_mode.value,
        "ocr_provider": settings.ocr_provider,
        "results": results,
    }
    return _last_probe
