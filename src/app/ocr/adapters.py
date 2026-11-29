"""阿里云 OCR 适配器。返回文字块、像素 bbox 与置信度。"""

from __future__ import annotations

import asyncio
import io
import json
import time
from typing import Any

from ..config import ExternalMode, settings
from ..core.cost import record_call
from ..core.ids import sha256_bytes
from ..llm.cache import ReplayMissError, get_cached, make_key, put_cached
from ..parsing.schemas import BBox, OcrBlock, OcrPage

OCR_PROVIDER_VERSION = "aliyun-advanced-1"


class OCRUnavailableError(RuntimeError):
    """OCR 不可用，且没有可回放结果。"""


def _bbox_from_pos(pos: list[dict[str, Any]]) -> BBox | None:
    if not pos:
        return None
    xs = [float(item.get("x", 0)) for item in pos]
    ys = [float(item.get("y", 0)) for item in pos]
    return BBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))


def _parse_payload(raw: Any, page: int) -> OcrPage:
    if isinstance(raw, str):
        data = json.loads(raw)
    elif isinstance(raw, dict):
        data = raw
    else:
        data = {}
    words = data.get("prism_wordsInfo") or data.get("prismWordsInfo") or data.get("words") or []
    blocks: list[OcrBlock] = []
    for item in words:
        text = item.get("word") or item.get("text") or ""
        bbox = _bbox_from_pos(item.get("pos") or item.get("position") or [])
        if not bbox or not text:
            continue
        confidence = item.get("prob")
        if confidence is not None:
            confidence = float(confidence) / (100.0 if float(confidence) > 1 else 1.0)
        blocks.append(OcrBlock(text=text, bbox=bbox, confidence=confidence))
    text = "\n".join(block.text for block in blocks)
    if not blocks and data.get("content"):
        text = str(data["content"])
    confidences = [b.confidence for b in blocks if b.confidence is not None]
    return OcrPage(
        page=page,
        blocks=blocks,
        text=text,
        mean_confidence=(sum(confidences) / len(confidences)) if confidences else None,
        provider="aliyun",
    )


class AliyunOCRClient:
    def __init__(self) -> None:
        self._client = None

    def _get_client(self):
        if self._client is None:
            if not settings.aliyun_access_key_id or not settings.aliyun_access_key_secret:
                raise OCRUnavailableError("阿里云 OCR AccessKey 未配置")
            from alibabacloud_ocr_api20210707.client import Client
            from alibabacloud_tea_openapi import models as open_api_models

            config = open_api_models.Config(
                access_key_id=settings.aliyun_access_key_id,
                access_key_secret=settings.aliyun_access_key_secret,
                endpoint=settings.aliyun_ocr_endpoint,
            )
            self._client = Client(config)
        return self._client

    def _recognize_sync(self, image_bytes: bytes) -> Any:
        from alibabacloud_ocr_api20210707 import models
        from alibabacloud_tea_util import models as util_models

        client = self._get_client()
        request = models.RecognizeAdvancedRequest(
            body=io.BytesIO(image_bytes),
            output_char_info=True,
            output_table=True,
        )
        runtime = util_models.RuntimeOptions(
            autoretry=True,
            max_attempts=2,
            connect_timeout=10000,
            read_timeout=20000,
        )
        response = client.recognize_advanced_with_options(request, runtime)
        body = response.body
        return getattr(body, "data", None) or getattr(body, "Data", None)

    async def recognize(self, image_bytes: bytes, *, page: int = 1) -> OcrPage:
        started = time.perf_counter()
        key = make_key(OCR_PROVIDER_VERSION, sha256_bytes(image_bytes), page)
        if settings.external_mode in (ExternalMode.replay, ExternalMode.auto):
            cached = get_cached("ocr", key)
            if cached:
                record_call(
                    kind="ocr",
                    model="aliyun_ocr",
                    node="parse_document",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    cached=True,
                    pages=1,
                )
                return _parse_payload(cached["response"], page)
        if settings.external_mode == ExternalMode.replay:
            raise ReplayMissError(f"replay 模式缺少 OCR 录制结果：{key[:12]}")
        try:
            raw = await asyncio.wait_for(
                asyncio.to_thread(self._recognize_sync, image_bytes),
                timeout=25,
            )
        except Exception as exc:  # noqa: BLE001
            record_call(
                kind="ocr",
                model="aliyun_ocr",
                node="parse_document",
                latency_ms=int((time.perf_counter() - started) * 1000),
                ok=False,
                error=str(exc),
                pages=1,
            )
            raise OCRUnavailableError(f"阿里云 OCR 调用失败：{exc}") from exc
        put_cached(
            "ocr",
            key,
            {
                "provider": OCR_PROVIDER_VERSION,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "response": raw,
            },
        )
        record_call(
            kind="ocr",
            model="aliyun_ocr",
            node="parse_document",
            latency_ms=int((time.perf_counter() - started) * 1000),
            pages=1,
        )
        return _parse_payload(raw, page)


_ocr: AliyunOCRClient | None = None


def get_ocr() -> AliyunOCRClient:
    global _ocr
    if _ocr is None:
        _ocr = AliyunOCRClient()
    return _ocr
