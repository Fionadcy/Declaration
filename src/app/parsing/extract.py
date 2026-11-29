"""字段抽取：文本层用确定性规则，OCR/自由文本用 DeepSeek，统一绑定证据。"""

from __future__ import annotations

import re
from typing import Any, Callable

from ..llm.adapters import DeepSeekClient
from ..llm.prompts import EXTRACT_SYSTEM, EXTRACT_USER, PROMPT_VERSION
from .normalizers import (
    normalize_amount_number,
    normalize_date,
    normalize_id,
    normalize_name,
    normalize_org,
    normalize_text,
)
from .schemas import BBox, FieldValue

FIELD_SPECS: dict[str, dict[str, str]] = {
    "application_form": {
        "applicant_name": "姓名",
        "id_number": "身份证号",
        "phone": "手机号码",
        "employer_name": "用人单位",
        "position": "岗位",
        "education_level": "学历",
        "school": "毕业院校",
        "major": "专业",
        "graduation_date": "毕业日期",
        "bank_card_no": "银行卡号",
        "bank_account_name": "开户名",
        "application_date": "申请日期",
        "subsidy_amount_cn": "补贴金额（大写）",
        "subsidy_amount_num": "补贴金额（小写）",
    },
    "id_card": {
        "applicant_name": "姓名",
        "id_number": "公民身份号码",
        "birth_date": "出生",
        "address": "住址",
        "id_valid_to": "有效期限",
    },
    "degree_certificate": {
        "applicant_name": "姓名",
        "school": "毕业院校",
        "major": "专业",
        "education_level": "学历",
        "graduation_date": "毕业日期",
        "certificate_no": "证书编号",
    },
    "social_security": {
        "applicant_name": "姓名",
        "id_number": "身份证号",
        "employer_name": "单位名称",
        "month_count": "缴费月数",
        "social_security_months": "缴费月份",
    },
}

NORMALIZERS: dict[str, Callable[[str], str]] = {
    "applicant_name": normalize_name,
    "bank_account_name": normalize_name,
    "id_number": normalize_id,
    "graduation_date": normalize_date,
    "application_date": normalize_date,
    "birth_date": normalize_date,
    "id_valid_to": normalize_date,
    "employer_name": normalize_org,
    "school": normalize_text,
    "major": normalize_text,
    "education_level": normalize_text,
    "position": normalize_text,
    "address": normalize_text,
    "certificate_no": normalize_text,
    "phone": lambda value: re.sub(r"\D", "", value or ""),
    "bank_card_no": lambda value: re.sub(r"\D", "", value or ""),
    "subsidy_amount_num": lambda value: (
        f"{normalize_amount_number(value):.2f}" if normalize_amount_number(value) is not None else ""
    ),
    "subsidy_amount_cn": normalize_text,
    "month_count": lambda value: re.sub(r"\D", "", value or ""),
    "social_security_months": normalize_text,
}


def _normalize(field_name: str, value: str) -> str:
    func = NORMALIZERS.get(field_name)
    if func is None:
        return normalize_text(value)
    try:
        return func(value)
    except Exception:  # noqa: BLE001
        return normalize_text(value)


def _bbox_from_pixel(bbox: dict[str, Any], page_width: int, page_height: int) -> BBox:
    return BBox(
        x0=float(bbox.get("x0", 0)),
        y0=float(bbox.get("y0", 0)),
        x1=float(bbox.get("x1", 0)),
        y1=float(bbox.get("y1", 0)),
        coordinate="pixel",
        page_width=page_width,
        page_height=page_height,
    )


def locate_in_blocks(value: str, blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not value:
        return None
    needle = value.strip()
    for block in blocks:
        text = str(block.get("text") or "").strip()
        if not text:
            continue
        if needle == text or needle in text or (len(needle) >= 3 and text in needle):
            return block
    if len(needle) >= 4:
        for block in blocks:
            text = str(block.get("text") or "").strip()
            if needle[:4] in text:
                return block
    return None


def regex_extract(
    doc_type: str,
    pages: list[dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    material_id: str,
) -> list[FieldValue]:
    labels = FIELD_SPECS.get(doc_type, {})
    findings: list[FieldValue] = []
    seen: set[str] = set()
    ordered = sorted(labels.items(), key=lambda item: len(item[1]), reverse=True)
    for page in pages:
        text = page.get("text", "")
        for field_name, label in ordered:
            if field_name in seen:
                continue
            match = re.search(rf"{re.escape(label)}\s*[:：]\s*([^\n\r]+)", text)
            if not match:
                continue
            raw = match.group(1).strip()
            raw = re.split(r"\s{2,}", raw)[0].strip("，,；; ")
            if not raw:
                continue
            seen.add(field_name)
            block = locate_in_blocks(raw, blocks_by_page.get(page["page"], []))
            bbox = None
            confidence = None
            source_text = match.group(0)
            if block:
                bbox = _bbox_from_pixel(
                    block.get("bbox", {}),
                    int(page.get("width", 0)),
                    int(page.get("height", 0)),
                )
                confidence = block.get("confidence")
            findings.append(
                FieldValue(
                    field_name=field_name,
                    raw_value=raw,
                    normalized_value=_normalize(field_name, raw),
                    doc_type=doc_type,
                    material_id=material_id,
                    page=int(page["page"]),
                    bbox=bbox,
                    confidence=confidence,
                    source_text=source_text,
                    source_type="native",
                    anchor_precision="bbox" if bbox else "page",
                )
            )
    if doc_type == "social_security":
        months = sorted(set(re.findall(r"20\d{2}[-年/]\d{1,2}", " ".join(p.get("text", "") for p in pages))))
        if months:
            existing = next((f for f in findings if f.field_name == "social_security_months"), None)
            if existing is None:
                findings.append(
                    FieldValue(
                        field_name="social_security_months",
                        raw_value=",".join(months),
                        normalized_value=",".join(months),
                        doc_type=doc_type,
                        material_id=material_id,
                        page=1,
                        source_type="native",
                        anchor_precision="page",
                    )
                )
    return findings


async def llm_extract(
    doc_type: str,
    pages: list[dict[str, Any]],
    blocks_by_page: dict[int, list[dict[str, Any]]],
    material_id: str,
    llm: DeepSeekClient,
    *,
    rule_version: str = "none",
) -> tuple[list[FieldValue], list[dict[str, Any]]]:
    specs = FIELD_SPECS.get(doc_type, {})
    field_list = "\n".join(f"- {name}：{label}" for name, label in specs.items())
    page_text = "\n".join(
        f"【第{page['page']}页】\n{page.get('text', '')[:4000]}" for page in pages
    )
    result = await llm.complete_json(
        EXTRACT_SYSTEM,
        EXTRACT_USER.format(doc_type=doc_type, field_list=field_list, page_text=page_text),
        prompt_version=PROMPT_VERSION,
        rule_version=rule_version,
        node=f"extract:{doc_type}",
    )
    fields: list[FieldValue] = []
    missing: list[dict[str, Any]] = []
    for item in result.data.get("fields", []) or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("field_name") or "")
        value = item.get("value")
        source_text = item.get("source_text")
        page_no = int(item.get("page") or 1)
        if name not in specs or value in (None, ""):
            continue
        raw = str(value).strip()
        if not source_text:
            missing.append({"doc_type": doc_type, "field_name": name, "reason": "no_source_text"})
            continue
        block = locate_in_blocks(str(source_text), blocks_by_page.get(page_no, []))
        if block is None:
            block = locate_in_blocks(raw, blocks_by_page.get(page_no, []))
        pages_lookup = {int(p["page"]): p for p in pages}
        page = pages_lookup.get(page_no, pages[0] if pages else {"width": 0, "height": 0})
        bbox = None
        confidence = None
        if block:
            bbox = _bbox_from_pixel(block.get("bbox", {}), int(page.get("width", 0)), int(page.get("height", 0)))
            confidence = block.get("confidence")
        fields.append(
            FieldValue(
                field_name=name,
                raw_value=raw,
                normalized_value=_normalize(name, raw),
                doc_type=doc_type,
                material_id=material_id,
                page=page_no,
                bbox=bbox,
                confidence=confidence,
                source_text=str(source_text),
                source_type="llm_extract",
                anchor_precision="bbox" if bbox else "page",
            )
        )
    return fields, missing
