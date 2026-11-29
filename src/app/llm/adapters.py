"""DeepSeek 文本模型与 Qwen-VL 视觉模型适配器（OpenAI 兼容协议）。"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from openai import AsyncOpenAI

from ..config import ExternalMode, settings
from ..core.cost import record_call
from ..parsing.schemas import BBox, OcrBlock, OcrPage
from .cache import ReplayMissError, get_cached, make_key, put_cached


class LLMFormatError(RuntimeError):
    """模型返回的不是可解析的 JSON。"""


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    prompt_version: str
    cached: bool = False
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMFormatError("模型输出中没有 JSON 对象")
        try:
            value = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMFormatError(f"模型输出 JSON 解析失败: {exc}") from exc
    if not isinstance(value, dict):
        raise LLMFormatError("模型输出不是 JSON 对象")
    return value


class DeepSeekClient:
    def __init__(self) -> None:
        self.model = settings.deepseek_model
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            if not settings.deepseek_api_key:
                raise RuntimeError("DEEPSEEK_API_KEY 未配置")
            self._client = AsyncOpenAI(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
            )
        return self._client

    async def complete_json(
        self,
        system: str,
        user: str,
        *,
        prompt_version: str,
        rule_version: str = "none",
        node: str = "",
        temperature: float = 0.0,
        max_tokens: int = 2000,
        timeout: float = 20.0,
        images: list[bytes] | None = None,
    ) -> LLMResult:
        image_hashes = [base64.b64encode(img).decode("ascii")[:64] for img in (images or [])]
        key = make_key(
            self.model, prompt_version, rule_version, temperature, system, user, image_hashes
        )
        started = time.perf_counter()

        if settings.external_mode in (ExternalMode.replay, ExternalMode.auto):
            cached = get_cached("llm", key)
            if cached:
                latency = int((time.perf_counter() - started) * 1000)
                record_call(
                    kind="llm",
                    model=cached.get("model", self.model),
                    node=node,
                    prompt_version=prompt_version,
                    latency_ms=latency,
                    cached=True,
                )
                return LLMResult(
                    data=cached["response"],
                    model=cached.get("model", self.model),
                    prompt_version=prompt_version,
                    cached=True,
                    latency_ms=latency,
                )
        if settings.external_mode == ExternalMode.replay:
            raise ReplayMissError(
                f"replay 模式缺少 LLM 录制结果：node={node or 'unknown'} key={key[:12]}"
            )

        content: str | list[dict[str, Any]] = user
        if images:
            content = [{"type": "text", "text": user}]
            for raw in images:
                b64 = base64.b64encode(raw).decode("ascii")
                content.append(
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
                )

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                client = self._get_client()
                response = await asyncio.wait_for(
                    client.chat.completions.create(
                        model=self.model,
                        messages=[
                            {"role": "system", "content": system},
                            {"role": "user", "content": content},
                        ],
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_format={"type": "json_object"},
                    ),
                    timeout=timeout,
                )
                choice = response.choices[0]
                text = choice.message.content or ""
                data = _extract_json(text)
                usage = response.usage
                result = LLMResult(
                    data=data,
                    model=self.model,
                    prompt_version=prompt_version,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                    extra={"finish_reason": choice.finish_reason},
                )
                put_cached(
                    "llm",
                    key,
                    {
                        "model": self.model,
                        "prompt_version": prompt_version,
                        "rule_version": rule_version,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "response": data,
                    },
                )
                record_call(
                    kind="llm",
                    model=self.model,
                    node=node,
                    prompt_version=prompt_version,
                    latency_ms=result.latency_ms,
                    cached=False,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                )
                return result
            except (asyncio.TimeoutError, LLMFormatError, Exception) as exc:  # noqa: BLE001
                last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.5 * (attempt + 1))
        record_call(
            kind="llm",
            model=self.model,
            node=node,
            prompt_version=prompt_version,
            latency_ms=int((time.perf_counter() - started) * 1000),
            cached=False,
            ok=False,
            error=str(last_error),
        )
        raise LLMFormatError(f"DeepSeek 调用失败：{last_error}")


class QwenVLClient:
    """视觉模型适配器。v1 不接线，保留给低质兜底扩展。"""

    def __init__(self) -> None:
        self.model = settings.qwen_vl_model
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            if not settings.dashscope_api_key:
                raise RuntimeError("DASHSCOPE_API_KEY 未配置")
            self._client = AsyncOpenAI(
                api_key=settings.dashscope_api_key,
                base_url=settings.dashscope_base_url,
            )
        return self._client

    async def describe(self, system: str, user: str, image: bytes, *, prompt_version: str) -> LLMResult:
        started = time.perf_counter()
        key = make_key(self.model, prompt_version, system, user, base64.b64encode(image).decode("ascii")[:64])
        if settings.external_mode in (ExternalMode.replay, ExternalMode.auto):
            cached = get_cached("vlm", key)
            if cached:
                latency = int((time.perf_counter() - started) * 1000)
                record_call(
                    kind="vlm",
                    model=self.model,
                    node="ocr_fallback",
                    prompt_version=prompt_version,
                    latency_ms=latency,
                    cached=True,
                )
                return LLMResult(
                    data=cached["response"],
                    model=self.model,
                    prompt_version=prompt_version,
                    cached=True,
                    latency_ms=latency,
                )
        if settings.external_mode == ExternalMode.replay:
            raise ReplayMissError("replay 模式缺少 VLM 录制结果")
        client = self._get_client()
        b64 = base64.b64encode(image).decode("ascii")
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64}"},
                            },
                        ],
                    },
                ],
                temperature=0.0,
                max_tokens=1500,
            ),
            timeout=30,
        )
        data = _extract_json(response.choices[0].message.content or "")
        put_cached(
            "vlm",
            key,
            {
                "model": self.model,
                "prompt_version": prompt_version,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "response": data,
            },
        )
        usage = response.usage
        result = LLMResult(
            data=data,
            model=self.model,
            prompt_version=prompt_version,
            latency_ms=int((time.perf_counter() - started) * 1000),
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        )
        record_call(
            kind="vlm",
            model=self.model,
            node="ocr_fallback",
            prompt_version=prompt_version,
            latency_ms=result.latency_ms,
            cached=False,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        )
        return result

    async def ocr_page(self, image: bytes, *, page: int, width: int, height: int) -> OcrPage:
        """阿里云 OCR 不可用时的兜底：返回近似 bbox，置信度为 None。"""
        system = (
            "你是 OCR 引擎。只输出 JSON，不要 Markdown，不要解释。"
            '格式：{"lines":[{"text":"...","bbox":[x0,y0,x1,y1]}]}。'
            "bbox 使用 0-1000 归一化坐标，左上角到右下角。逐行输出，保留中文标签和值。"
        )
        user = "提取这张图片中的全部文字，按行输出，保留标签、冒号和值。"
        result = await self.describe(system, user, image, prompt_version="vlm-ocr-2026.1")
        lines = result.data.get("lines") or []
        blocks: list[OcrBlock] = []
        texts: list[str] = []
        for item in lines:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            bbox = item.get("bbox") or []
            if not text:
                continue
            if len(bbox) == 4:
                x0, y0, x1, y1 = (float(value) for value in bbox)
                pixel = BBox(
                    x0=max(min(x0 / 1000 * width, width), 0),
                    y0=max(min(y0 / 1000 * height, height), 0),
                    x1=max(min(x1 / 1000 * width, width), 0),
                    y1=max(min(y1 / 1000 * height, height), 0),
                    coordinate="pixel",
                    page_width=width,
                    page_height=height,
                )
            else:
                pixel = BBox(x0=0, y0=0, x1=width, y1=height, page_width=width, page_height=height)
            blocks.append(OcrBlock(text=text, bbox=pixel, confidence=None))
            texts.append(text)
        text = "\n".join(texts)
        if not blocks and result.data.get("text"):
            text = str(result.data["text"])
        return OcrPage(
            page=page,
            width=width,
            height=height,
            blocks=blocks,
            text=text,
            mean_confidence=None,
            provider="qwen-vl",
        )


_llm: DeepSeekClient | None = None
_vlm: QwenVLClient | None = None


def get_llm() -> DeepSeekClient:
    global _llm
    if _llm is None:
        _llm = DeepSeekClient()
    return _llm


def get_vlm() -> QwenVLClient:
    global _vlm
    if _vlm is None:
        _vlm = QwenVLClient()
    return _vlm
