from datetime import date

from src.app.rules.engine import RuleEngine
from src.app.rules.evaluators import DocRef, FieldRef, RuleContext
from src.app.rules.loader import load_rule_pack


def _engine() -> RuleEngine:
    return RuleEngine(load_rule_pack())


def _ctx(fields=None, docs=None) -> RuleContext:
    return RuleContext(
        application={"application_date": "2026-04-15"},
        fields=fields or [],
        docs=docs or [],
        as_of_date=date(2026, 4, 15),
    )


def test_l1_missing_social_security():
    docs = [
        DocRef("m1", "application_form", page_count=1, parse_status="ok", size=10),
        DocRef("m2", "id_card", page_count=1, parse_status="ok", size=10),
        DocRef("m3", "degree_certificate", page_count=1, parse_status="ok", size=10),
    ]
    findings = _engine().evaluate_layer("L1", _ctx(docs=docs))
    assert any(f.rule_id == "L1-DOC-001" and f.severity == "blocker" for f in findings)


def test_l2_digital_quality_skipped():
    docs = [
        DocRef(
            "m1",
            "application_form",
            page_count=1,
            parse_status="ok",
            quality=[{"page": 1, "mean_confidence": 0.99, "blur_score": None, "glare_ratio": None, "rotation": None}],
        )
    ]
    assert _engine().evaluate_layer("L2", _ctx(docs=docs)) == []


def test_l3_amount_case_mismatch():
    fields = [
        FieldRef("subsidy_amount_cn", "application_form", "m1", raw_value="伍万元整", normalized_value="伍万元整"),
        FieldRef("subsidy_amount_num", "application_form", "m1", raw_value="30000.00", normalized_value="30000.00"),
    ]
    findings = _engine().evaluate_layer("L3", _ctx(fields=fields))
    assert any(f.rule_id == "L3-AMOUNT-001" for f in findings)


def test_l4_social_security_months():
    fields = [
        FieldRef("month_count", "social_security", "m4", raw_value="2", normalized_value="2"),
    ]
    docs = [DocRef("m4", "social_security", page_count=1, parse_status="ok")]
    findings = _engine().evaluate_layer("L4", _ctx(fields=fields, docs=docs))
    assert any(f.rule_id == "L4-SS-001" and f.severity == "blocker" for f in findings)


def test_l4_age_limit():
    fields = [
        FieldRef("birth_date", "id_card", "m2", raw_value="1990-01-01", normalized_value="1990-01-01"),
    ]
    findings = _engine().evaluate_layer("L4", _ctx(fields=fields))
    assert any(f.rule_id == "L4-AGE-001" for f in findings)
