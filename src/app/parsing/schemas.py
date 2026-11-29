"""解析与抽取的 Pydantic 契约。State 中只保存这些模型的 JSON 化结果。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class BBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float
    coordinate: Literal["pixel", "normalized"] = "pixel"
    page_width: int | None = None
    page_height: int | None = None


class OcrBlock(BaseModel):
    text: str
    bbox: BBox
    confidence: float | None = None


class OcrPage(BaseModel):
    page: int = 1
    width: int = 0
    height: int = 0
    blocks: list[OcrBlock] = Field(default_factory=list)
    text: str = ""
    mean_confidence: float | None = None
    provider: str = "aliyun"


class QualityReport(BaseModel):
    page: int = 1
    mean_confidence: float | None = None
    blur_score: float | None = None
    glare_ratio: float | None = None
    rotation: float | None = None
    block_count: int = 0
    width: int = 0
    height: int = 0


class FieldValue(BaseModel):
    field_name: str
    raw_value: str | None = None
    normalized_value: str | None = None
    doc_type: str
    material_id: str
    document_id: str | None = None
    page: int = 1
    bbox: BBox | None = None
    confidence: float | None = None
    source_text: str | None = None
    source_type: Literal["native", "ocr", "vlm", "llm_extract", "rule"] = "native"
    anchor_precision: Literal["bbox", "crop", "page", "document"] = "bbox"


class ParsedDocument(BaseModel):
    material_id: str
    document_id: str | None = None
    doc_type: str
    sha256: str
    page_count: int
    pages: list[OcrPage] = Field(default_factory=list)
    quality: list[QualityReport] = Field(default_factory=list)
    chain: list[str] = Field(default_factory=list)
    confidence: float | None = None
    status: Literal["ok", "partial", "failed"] = "ok"
    error: str | None = None
    missing_evidence: list[dict[str, Any]] = Field(default_factory=list)


class ParseResult(BaseModel):
    document: ParsedDocument
    fields: list[FieldValue] = Field(default_factory=list)

    def to_state(self) -> dict[str, Any]:
        return {
            "document": self.document.model_dump(mode="json"),
            "fields": [field.model_dump(mode="json") for field in self.fields],
        }


class ExtractResult(BaseModel):
    fields: list[FieldValue] = Field(default_factory=list)


class QualitySummary(BaseModel):
    pages: list[QualityReport] = Field(default_factory=list)

    @property
    def worst_confidence(self) -> float | None:
        values = [p.mean_confidence for p in self.pages if p.mean_confidence is not None]
        return min(values) if values else None
