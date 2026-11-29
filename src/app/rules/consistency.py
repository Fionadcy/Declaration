"""跨材料一致性校验。冲突保留两侧证据，标记 needs_human，不自动裁决。"""

from __future__ import annotations

from typing import Callable

from ..parsing.normalizers import (
    normalize_date,
    normalize_id,
    normalize_name,
    normalize_org,
    similarity,
)
from .evaluators import DOC_LABELS, FieldRef, Finding, RuleContext

CONSISTENCY_RULES = [
    {
        "id": "X-NAME-001",
        "layer": "X",
        "category": "consistency",
        "title": "姓名跨材料一致",
        "basis": "《江州市青年人才生活补贴实施办法（2026）》材料一致性要求",
        "severity": "major",
        "evaluator": "consistency_name",
        "params": {"fields": ["applicant_name"]},
        "suggestion": "请核对申请表、身份证、学历证书中的姓名，确认哪一侧正确后补正；系统不自动选择。",
    },
    {
        "id": "X-ID-001",
        "layer": "X",
        "category": "consistency",
        "title": "证件号跨材料一致",
        "basis": "《江州市青年人才生活补贴实施办法（2026）》材料一致性要求",
        "severity": "major",
        "evaluator": "consistency_id",
        "params": {"fields": ["id_number"]},
        "suggestion": "请核对申请表、身份证、社保缴纳证明中的证件号；两侧证据均保留，由审核员裁决。",
    },
    {
        "id": "X-ORG-001",
        "layer": "X",
        "category": "consistency",
        "title": "单位名称跨材料一致",
        "basis": "《江州市青年人才生活补贴实施办法（2026）》材料一致性要求",
        "severity": "major",
        "evaluator": "consistency_org",
        "params": {"fields": ["employer_name"]},
        "suggestion": "请核对申请表与社保缴纳证明中的单位名称；后缀差异可归一，核心词不同必须人工确认。",
    },
    {
        "id": "X-DATE-001",
        "layer": "X",
        "category": "consistency",
        "title": "毕业日期跨材料一致",
        "basis": "《江州市青年人才生活补贴实施办法（2026）》材料一致性要求",
        "severity": "major",
        "evaluator": "consistency_date",
        "params": {"fields": ["graduation_date"]},
        "suggestion": "请核对申请表与学历证书中的毕业日期。",
    },
]


def _precision(fields: list[FieldRef]) -> str:
    if fields and all(item.bbox for item in fields):
        return "bbox"
    if any(item.bbox for item in fields):
        return "crop"
    return "page"


def _compare(
    ctx: RuleContext,
    field_name: str,
    rule_id: str,
    label: str,
    normalizer: Callable[[str], str],
) -> list[Finding]:
    items = ctx.by_name(field_name)
    doc_types = {item.doc_type for item in items}
    if len(doc_types) < 2:
        return []

    seen: dict[str, list[FieldRef]] = {}
    for item in items:
        key = normalizer(item.value)
        if not key:
            continue
        seen.setdefault(key, []).append(item)

    if len(seen) <= 1:
        return []

    # 只报告第一组冲突，避免同一字段刷出多条
    keys = sorted(seen)
    left_key, right_key = keys[0], keys[1]
    left = seen[left_key][0]
    right = seen[right_key][0]
    ratio = similarity(left_key, right_key)
    hint = "疑似笔误" if ratio >= 0.8 else "不一致"
    description = (
        f"{label}在{DOC_LABELS.get(left.doc_type, left.doc_type)}中为“{left.value}”，"
        f"在{DOC_LABELS.get(right.doc_type, right.doc_type)}中为“{right.value}”（{hint}）。"
        f"冲突不自动裁决，请审核员核验两侧原文。"
    )
    evidence = []
    for item, side in ((left, "材料 A"), (right, "材料 B")):
        evidence.append(
            {
                "material_id": item.material_id,
                "doc_type": item.doc_type,
                "doc_label": DOC_LABELS.get(item.doc_type, item.doc_type),
                "page": item.page,
                "bbox": item.bbox,
                "source_text": item.source_text or item.raw_value,
                "side_label": side,
            }
        )
    return [
        Finding(
            rule_id=rule_id,
            layer="X",
            category="consistency",
            title=f"{label}跨材料不一致",
            description=description,
            severity="major",
            suggestion="请核对两份材料的原件；确认哪一侧正确后补正，系统不会自动选择。",
            basis="《江州市青年人才生活补贴实施办法（2026）》材料一致性要求",
            field=field_name,
            doc_type=left.doc_type,
            normalized_value=f"{left_key}|{right_key}",
            evidence=evidence,
            anchor_precision=_precision([left, right]),
            source="consistency",
        )
    ]


def check_consistency(ctx: RuleContext) -> list[Finding]:
    aliases = ctx.org_aliases()
    findings: list[Finding] = []
    findings += _compare(ctx, "applicant_name", "X-NAME-001", "姓名", normalize_name)
    findings += _compare(ctx, "id_number", "X-ID-001", "证件号", normalize_id)
    findings += _compare(
        ctx,
        "employer_name",
        "X-ORG-001",
        "单位名称",
        lambda value: normalize_org(value, aliases),
    )
    findings += _compare(ctx, "graduation_date", "X-DATE-001", "毕业日期", normalize_date)
    return findings
