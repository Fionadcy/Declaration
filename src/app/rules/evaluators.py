"""确定性规则求值器。每个函数接收 RuleContext 与规则参数，返回 Finding 列表。"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import date
from typing import Any

from ..parsing.normalizers import (
    age_at,
    birth_date_from_id,
    chinese_amount_to_number,
    id_checksum_valid,
    luhn_check,
    normalize_amount_number,
    normalize_name,
    normalize_text,
    parse_date,
)

DOC_TYPES = ("application_form", "id_card", "degree_certificate", "social_security")

DOC_LABELS = {
    "application_form": "申请表",
    "id_card": "身份证",
    "degree_certificate": "学历证书",
    "social_security": "社保缴纳证明",
}


@dataclass
class FieldRef:
    field_name: str
    doc_type: str
    material_id: str
    raw_value: str | None = None
    normalized_value: str | None = None
    page: int = 1
    bbox: dict[str, Any] | None = None
    confidence: float | None = None
    source_text: str | None = None
    source_type: str = "native"

    @property
    def value(self) -> str:
        return self.normalized_value if self.normalized_value not in (None, "") else (self.raw_value or "")

    def evidence(self, side: str | None = None) -> dict[str, Any]:
        return {
            "material_id": self.material_id,
            "doc_type": self.doc_type,
            "doc_label": DOC_LABELS.get(self.doc_type, self.doc_type),
            "page": self.page,
            "bbox": self.bbox,
            "source_text": self.source_text or self.raw_value,
            "side_label": side,
        }


@dataclass
class DocRef:
    material_id: str
    doc_type: str
    page_count: int = 0
    parse_status: str = "pending"
    size: int = 0
    quality: list[dict[str, Any]] = dc_field(default_factory=list)
    chain: list[str] = dc_field(default_factory=list)


@dataclass
class RuleContext:
    application: dict[str, Any]
    fields: list[FieldRef]
    docs: list[DocRef]
    memory: dict[str, Any] = dc_field(default_factory=dict)
    as_of_date: date = dc_field(default_factory=date.today)

    def by_name(self, name: str, doc_type: str | None = None) -> list[FieldRef]:
        return [
            f
            for f in self.fields
            if f.field_name == name and (doc_type is None or f.doc_type == doc_type) and f.value
        ]

    def first(self, name: str, doc_type: str | None = None) -> FieldRef | None:
        items = self.by_name(name, doc_type)
        return items[0] if items else None

    def doc(self, doc_type: str) -> DocRef | None:
        for item in self.docs:
            if item.doc_type == doc_type:
                return item
        return None

    def org_aliases(self) -> dict[str, str]:
        aliases = self.memory.get("org_aliases") if isinstance(self.memory, dict) else None
        return aliases if isinstance(aliases, dict) else {}


@dataclass
class Finding:
    rule_id: str
    layer: str
    category: str
    title: str
    description: str
    severity: str
    suggestion: str = ""
    basis: str = ""
    field: str = ""
    doc_type: str = ""
    normalized_value: str = ""
    evidence: list[dict[str, Any]] = dc_field(default_factory=list)
    anchor_precision: str = "bbox"
    source: str = "rule"

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "layer": self.layer,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "severity": self.severity,
            "suggestion": self.suggestion,
            "basis": self.basis,
            "field": self.field,
            "doc_type": self.doc_type,
            "normalized_value": self.normalized_value,
            "evidence": self.evidence,
            "anchor_precision": self.anchor_precision,
            "source": self.source,
        }


def _finding(
    rule: dict[str, Any],
    message: str,
    *,
    fields: list[FieldRef] | None = None,
    field_name: str = "",
    doc_type: str = "",
    normalized_value: str = "",
    anchor_precision: str = "bbox",
    title: str | None = None,
    severity: str | None = None,
) -> Finding:
    evidence = [item.evidence() for item in (fields or [])]
    if fields and all(item.bbox for item in fields):
        anchor_precision = "bbox"
    elif fields and any(item.bbox for item in fields):
        anchor_precision = "crop"
    elif fields:
        anchor_precision = "page"
    # 没有字段证据时保留调用方传入的精度（例如 L2 页面级质量疑点）
    return Finding(
        rule_id=rule["id"],
        layer=rule.get("layer", ""),
        category=rule.get("category", ""),
        title=title or rule.get("title", rule["id"]),
        description=message,
        severity=severity or rule.get("severity", "major"),
        suggestion=rule.get("suggestion", ""),
        basis=rule.get("basis", ""),
        field=field_name,
        doc_type=doc_type,
        normalized_value=normalized_value,
        evidence=evidence,
        anchor_precision=anchor_precision,
        source="rule",
    )


def required_docs_present(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    required = rule.get("params", {}).get("required", list(DOC_TYPES))
    present = {doc.doc_type for doc in ctx.docs if doc.parse_status != "missing"}
    findings: list[Finding] = []
    for doc_type in required:
        if doc_type in present:
            continue
        label = DOC_LABELS.get(doc_type, doc_type)
        findings.append(
            _finding(
                rule,
                f"缺少必备材料：{label}。",
                doc_type=doc_type,
                field_name=doc_type,
                normalized_value=doc_type,
                title=f"缺少{label}",
            )
        )
    return findings


def min_pages(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    threshold = int(rule.get("params", {}).get("min_pages", 1))
    findings: list[Finding] = []
    for doc in ctx.docs:
        if doc.parse_status == "missing":
            continue
        if doc.page_count < threshold:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}仅 {doc.page_count} 页，少于要求的 {threshold} 页。",
                    doc_type=doc.doc_type,
                    field_name="page_count",
                    normalized_value=doc.doc_type,
                )
            )
    return findings


def file_non_empty(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for doc in ctx.docs:
        if doc.parse_status == "missing":
            continue
        if doc.size <= 0:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}文件为空。",
                    doc_type=doc.doc_type,
                    field_name="file",
                    normalized_value=doc.doc_type,
                )
            )
    return findings


def ocr_confidence(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    threshold = float(rule.get("params", {}).get("min_confidence", 0.75))
    findings: list[Finding] = []
    for doc in ctx.docs:
        values = [p.get("mean_confidence") for p in doc.quality if p.get("mean_confidence") is not None]
        if not values:
            continue
        worst = min(values)
        if worst < threshold:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}识别平均置信度 {worst:.2f}，低于 {threshold:.2f}，可能存在模糊或反光。",
                    doc_type=doc.doc_type,
                    field_name="ocr_confidence",
                    normalized_value=f"{worst:.2f}",
                    anchor_precision="page",
                )
            )
    return findings


def blur_score(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    threshold = float(rule.get("params", {}).get("min_blur", 80.0))
    findings: list[Finding] = []
    for doc in ctx.docs:
        values = [p.get("blur_score") for p in doc.quality if p.get("blur_score") is not None]
        if values and min(values) < threshold:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}存在模糊页（清晰度 {min(values):.1f}，阈值 {threshold:.1f}）。",
                    doc_type=doc.doc_type,
                    field_name="blur_score",
                    normalized_value=f"{min(values):.1f}",
                    anchor_precision="page",
                )
            )
    return findings


def glare_ratio(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    threshold = float(rule.get("params", {}).get("max_glare", 0.30))
    findings: list[Finding] = []
    for doc in ctx.docs:
        values = [p.get("glare_ratio") for p in doc.quality if p.get("glare_ratio") is not None]
        if values and max(values) > threshold:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}存在反光区域（占比 {max(values):.2f}，阈值 {threshold:.2f}）。",
                    doc_type=doc.doc_type,
                    field_name="glare_ratio",
                    normalized_value=f"{max(values):.2f}",
                    anchor_precision="page",
                )
            )
    return findings


def rotation(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    threshold = float(rule.get("params", {}).get("max_rotation", 5.0))
    findings: list[Finding] = []
    for doc in ctx.docs:
        values = [abs(p.get("rotation")) for p in doc.quality if p.get("rotation") is not None]
        if values and max(values) > threshold:
            findings.append(
                _finding(
                    rule,
                    f"{DOC_LABELS.get(doc.doc_type, doc.doc_type)}存在倾斜（{max(values):.1f}°，阈值 {threshold:.1f}°）。",
                    doc_type=doc.doc_type,
                    field_name="rotation",
                    normalized_value=f"{max(values):.1f}",
                    anchor_precision="page",
                )
            )
    return findings


def id_checksum(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for item in ctx.by_name("id_number"):
        if id_checksum_valid(item.value):
            continue
        findings.append(
            _finding(
                rule,
                f"{DOC_LABELS.get(item.doc_type, item.doc_type)}中的证件号 {item.value} 校验位不正确。",
                fields=[item],
                field_name="id_number",
                doc_type=item.doc_type,
                normalized_value=item.value,
            )
        )
    return findings


def date_parseable(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    names = rule.get("params", {}).get("fields", [])
    findings: list[Finding] = []
    for name in names:
        for item in ctx.by_name(name):
            if parse_date(item.value) is None:
                findings.append(
                    _finding(
                        rule,
                        f"字段 {name} 的日期“{item.value}”无法解析。",
                        fields=[item],
                        field_name=name,
                        doc_type=item.doc_type,
                        normalized_value=item.value,
                    )
                )
    return findings


def amount_case_match(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    cn = ctx.first("subsidy_amount_cn", "application_form")
    num = ctx.first("subsidy_amount_num", "application_form")
    if not cn or not num:
        return []
    cn_value = chinese_amount_to_number(cn.value)
    num_value = normalize_amount_number(num.value)
    if cn_value is None or num_value is None:
        return []
    if abs(cn_value - num_value) < 0.01:
        return []
    return [
        _finding(
            rule,
            f"申请表补贴金额大写“{cn.value}”（{cn_value:.0f}）与小写“{num.value}”（{num_value:.0f}）不一致。",
            fields=[cn, num],
            field_name="subsidy_amount",
            doc_type="application_form",
            normalized_value=f"{cn_value:.0f}|{num_value:.0f}",
        )
    ]


def name_length(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for item in ctx.by_name("applicant_name"):
        if 2 <= len(normalize_name(item.value)) <= 20:
            continue
        findings.append(
            _finding(
                rule,
                f"姓名“{item.value}”长度异常。",
                fields=[item],
                field_name="applicant_name",
                doc_type=item.doc_type,
                normalized_value=normalize_name(item.value),
            )
        )
    return findings


def luhn(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for item in ctx.by_name("bank_card_no"):
        if luhn_check(item.value):
            continue
        findings.append(
            _finding(
                rule,
                "银行卡号未通过 Luhn 校验。",
                fields=[item],
                field_name="bank_card_no",
                doc_type=item.doc_type,
                normalized_value=item.value,
            )
        )
    return findings


def phone_format(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for item in ctx.by_name("phone"):
        digits = "".join(ch for ch in item.value if ch.isdigit())
        if len(digits) == 11 and digits.startswith("1"):
            continue
        findings.append(
            _finding(
                rule,
                f"手机号“{item.value}”格式不正确。",
                fields=[item],
                field_name="phone",
                doc_type=item.doc_type,
                normalized_value=item.value,
            )
        )
    return findings


_EDU_RANK = {
    "博士": 4,
    "博士研究生": 4,
    "硕士": 3,
    "硕士研究生": 3,
    "研究生": 3,
    "本科": 2,
    "学士": 2,
    "大专": 1,
    "专科": 1,
}


def _education_rank(value: str) -> int:
    text = normalize_text(value)
    for key, rank in _EDU_RANK.items():
        if key in text:
            return rank
    return 0


def age_limit(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    max_age = int(rule.get("params", {}).get("max_age", 35))
    birth = None
    birth_field = ctx.first("birth_date", "id_card")
    if birth_field:
        birth = parse_date(birth_field.value)
    if birth is None:
        id_field = ctx.first("id_number", "id_card")
        if id_field:
            birth = birth_date_from_id(id_field.value)
    if birth is None:
        return []
    age = age_at(birth, ctx.as_of_date)
    if age is None or age <= max_age:
        return []
    return [
        _finding(
            rule,
            f"申报人年龄 {age} 周岁，超过上限 {max_age} 周岁。",
            fields=[item for item in (birth_field, ctx.first("id_number", "id_card")) if item],
            field_name="birth_date",
            doc_type="id_card",
            normalized_value=str(age),
        )
    ]


def education_min(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    minimum = int(rule.get("params", {}).get("min_rank", 2))
    field_item = ctx.first("education_level", "degree_certificate") or ctx.first("education_level")
    if not field_item:
        return []
    rank = _education_rank(field_item.value)
    if rank >= minimum:
        return []
    return [
        _finding(
            rule,
            f"学历“{field_item.value}”低于要求的本科及以上。",
            fields=[field_item],
            field_name="education_level",
            doc_type=field_item.doc_type,
            normalized_value=field_item.value,
        )
    ]


def social_security_months(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    minimum = int(rule.get("params", {}).get("min_months", 3))
    doc = ctx.doc("social_security")
    if not doc:
        return []
    month_field = ctx.first("month_count", "social_security")
    months_field = ctx.first("social_security_months", "social_security")
    count = None
    if month_field:
        try:
            count = int(float(month_field.value))
        except ValueError:
            count = None
    if count is None and months_field:
        count = len([m for m in months_field.value.split(",") if m.strip()])
    if count is None or count >= minimum:
        return []
    return [
        _finding(
            rule,
            f"社保已缴纳 {count} 个月，少于要求的连续 {minimum} 个月。",
            fields=[item for item in (month_field, months_field) if item],
            field_name="month_count",
            doc_type="social_security",
            normalized_value=str(count),
        )
    ]


def bank_name_match(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    account = ctx.first("bank_account_name", "application_form")
    applicant = ctx.first("applicant_name", "application_form") or ctx.first("applicant_name")
    if not account or not applicant:
        return []
    if normalize_name(account.value) == normalize_name(applicant.value):
        return []
    return [
        _finding(
            rule,
            f"银行卡户名“{account.value}”与申报人“{applicant.value}”不一致。",
            fields=[account, applicant],
            field_name="bank_account_name",
            doc_type="application_form",
            normalized_value=normalize_name(account.value),
        )
    ]


_STANDARD_AMOUNT = {
    4: 50000,
    3: 30000,
    2: 10000,
}


def subsidy_amount_standard(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    edu = ctx.first("education_level", "degree_certificate") or ctx.first("education_level")
    amount = ctx.first("subsidy_amount_num", "application_form")
    if not edu or not amount:
        return []
    rank = _education_rank(edu.value)
    standard = _STANDARD_AMOUNT.get(rank)
    actual = normalize_amount_number(amount.value)
    if standard is None or actual is None or abs(actual - standard) < 0.01:
        return []
    return [
        _finding(
            rule,
            f"补贴金额 {actual:.0f} 元与{edu.value}标准 {standard} 元不符。",
            fields=[amount, edu],
            field_name="subsidy_amount_num",
            doc_type="application_form",
            normalized_value=f"{actual:.0f}",
        )
    ]


def required_field_present(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    params = rule.get("params", {})
    field_name = params.get("field", "")
    doc_type = params.get("doc_type")
    if ctx.first(field_name, doc_type):
        return []
    label = DOC_LABELS.get(doc_type or "", doc_type or "材料")
    return [
        _finding(
            rule,
            f"{label}缺少必要字段：{field_name}。",
            field_name=field_name,
            doc_type=doc_type or "",
            normalized_value=field_name,
        )
    ]


def employer_city(ctx: RuleContext, rule: dict[str, Any]) -> list[Finding]:
    city = rule.get("params", {}).get("city", "江州")
    employer = ctx.first("employer_name", "application_form") or ctx.first("employer_name")
    if not employer:
        return []
    if city in employer.value:
        return []
    return [
        _finding(
            rule,
            f"用人单位“{employer.value}”未体现{city}市注册信息。",
            fields=[employer],
            field_name="employer_name",
            doc_type=employer.doc_type,
            normalized_value=employer.value,
        )
    ]


REGISTRY = {
    "required_docs_present": required_docs_present,
    "min_pages": min_pages,
    "file_non_empty": file_non_empty,
    "ocr_confidence": ocr_confidence,
    "blur_score": blur_score,
    "glare_ratio": glare_ratio,
    "rotation": rotation,
    "id_checksum": id_checksum,
    "date_parseable": date_parseable,
    "amount_case_match": amount_case_match,
    "name_length": name_length,
    "luhn": luhn,
    "phone_format": phone_format,
    "age_limit": age_limit,
    "education_min": education_min,
    "social_security_months": social_security_months,
    "bank_name_match": bank_name_match,
    "subsidy_amount_standard": subsidy_amount_standard,
    "employer_city": employer_city,
    "required_field_present": required_field_present,
}
