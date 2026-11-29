"""材料解析链：文本层优先，扫描件走 OCR；低质页生成 L2 疑点，不调用 VLM。"""

from __future__ import annotations

import time
from typing import Any

from ..config import settings
from ..llm.adapters import DeepSeekClient, get_llm, get_vlm
from ..ocr.adapters import OCRUnavailableError, get_ocr
from ..ocr.preprocess import np_to_png, quality_report, redact_pii
from ..storage.files import save_page
from .extract import llm_extract, regex_extract
from .pdf import has_text_layer, render_page, text_pages, word_blocks
from .schemas import OcrBlock, OcrPage, ParsedDocument, ParseResult, QualityReport

PARSER_VERSION = "pipeline-2026.1"


class ParsePipeline:
    def __init__(self, llm: DeepSeekClient | None = None) -> None:
        self.llm = llm or get_llm()
        self.ocr = get_ocr()

    async def parse(
        self,
        doc_type: str,
        material_id: str,
        sha256: str,
        data: bytes,
        *,
        rule_version: str = "none",
    ) -> ParseResult:
        started = time.perf_counter()
        pages_meta = text_pages(data)
        using_text_layer = has_text_layer(pages_meta)
        chain: list[str] = ["text_layer" if using_text_layer else "ocr"]
        ocr_pages: list[OcrPage] = []
        qualities: list[QualityReport] = []
        blocks_by_page: dict[int, list[dict[str, Any]]] = {}
        normalized_pages: list[dict[str, Any]] = []
        failed_pages = 0
        used_vlm = False

        for index, page in enumerate(pages_meta):
            page_no = index + 1
            image = render_page(data, index, dpi=200)
            height, width = image.shape[:2]
            text = page.get("text", "")
            is_text_layer = len(text.strip()) >= 40
            if is_text_layer:
                blocks = word_blocks(data, index, dpi=200)
                mean_conf = 0.99
                page_provider = "text_layer"
            else:
                blocks = []
                text = ""
                mean_conf = None
                page_provider = "failed"
                order = (
                    ["qwen_vl", "aliyun"]
                    if settings.ocr_provider == "qwen_vl"
                    else ["aliyun", "qwen_vl"]
                )
                for candidate in order:
                    try:
                        if candidate == "aliyun":
                            if not settings.aliyun_access_key_id:
                                raise OCRUnavailableError("阿里云 OCR 未配置")
                            ocr_page = await self.ocr.recognize(np_to_png(image), page=page_no)
                            blocks = [block.model_dump(mode="json") for block in ocr_page.blocks]
                            text = ocr_page.text
                            mean_conf = ocr_page.mean_confidence
                            page_provider = "aliyun"
                            chain.append("ocr")
                            break
                        if not settings.dashscope_api_key:
                            raise RuntimeError("DashScope key 未配置")
                        vlm_page = await get_vlm().ocr_page(
                            np_to_png(image),
                            page=page_no,
                            width=width,
                            height=height,
                        )
                        blocks = [block.model_dump(mode="json") for block in vlm_page.blocks]
                        text = vlm_page.text
                        mean_conf = None
                        used_vlm = True
                        page_provider = "qwen-vl"
                        chain.append("vlm_ocr")
                        break
                    except Exception:  # noqa: BLE001
                        continue
                if page_provider == "failed":
                    blocks = []
                    text = ""
                    mean_conf = 0.0
                    failed_pages += 1
                    chain.append("ocr_failed")

            quality = quality_report(
                image,
                page=page_no,
                mean_confidence=mean_conf,
                block_count=len(blocks),
            )
            if is_text_layer:
                # 文本层页面不参与模糊/反光/旋转检查，避免把白底误判为反光
                quality["blur_score"] = None
                quality["glare_ratio"] = None
                quality["rotation"] = None
            qualities.append(QualityReport(**quality))
            blocks_by_page[page_no] = blocks
            normalized_pages.append(
                {"page": page_no, "text": text, "width": width, "height": height}
            )

            save_page(material_id, page_no, np_to_png(image))
            redacted = redact_pii(image, blocks)
            save_page(material_id, page_no, np_to_png(redacted), redacted=True)

            ocr_pages.append(
                OcrPage(
                    page=page_no,
                    width=width,
                    height=height,
                    blocks=[OcrBlock(**block) for block in blocks],
                    text=text,
                    mean_confidence=mean_conf,
                    provider=page_provider,
                )
            )

        fields = regex_extract(doc_type, normalized_pages, blocks_by_page, material_id)
        missing_evidence: list[dict[str, Any]] = []
        if len(fields) < 3:
            try:
                llm_fields, missing_evidence = await llm_extract(
                    doc_type,
                    normalized_pages,
                    blocks_by_page,
                    material_id,
                    self.llm,
                    rule_version=rule_version,
                )
                if llm_fields:
                    chain.append("llm_extract")
                    fields = llm_fields
            except Exception:  # noqa: BLE001
                chain.append("llm_extract_failed")

        if used_vlm:
            for field in fields:
                field.source_type = "vlm"
                field.anchor_precision = "crop" if field.bbox else "page"

        status = "ok"
        if failed_pages and failed_pages == len(pages_meta):
            status = "failed"
        elif failed_pages:
            status = "partial"

        confidences = [item.mean_confidence for item in qualities if item.mean_confidence is not None]
        document = ParsedDocument(
            material_id=material_id,
            doc_type=doc_type,
            sha256=sha256,
            page_count=len(pages_meta),
            pages=ocr_pages,
            quality=qualities,
            chain=chain,
            confidence=(sum(confidences) / len(confidences)) if confidences else None,
            status=status,
            error=None if failed_pages == 0 else f"{failed_pages} 页解析失败",
            missing_evidence=missing_evidence,
        )
        doc = document.model_copy(
            update={
                "pages": [
                    page.model_copy(update={"text": page.text[:20000]}) for page in ocr_pages
                ]
            }
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        doc.chain = chain + [f"elapsed_ms:{elapsed}"]
        return ParseResult(document=doc, fields=fields)


_pipeline: ParsePipeline | None = None


def get_pipeline() -> ParsePipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = ParsePipeline()
    return _pipeline
