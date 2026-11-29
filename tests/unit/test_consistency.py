from src.app.rules.consistency import check_consistency
from src.app.rules.evaluators import FieldRef, RuleContext


def test_name_conflict_keeps_two_evidences():
    fields = [
        FieldRef("applicant_name", "application_form", "m1", raw_value="张伟", normalized_value="张伟", page=1, bbox={"x0": 1, "y0": 1, "x1": 2, "y1": 2}),
        FieldRef("applicant_name", "degree_certificate", "m3", raw_value="张玮", normalized_value="张玮", page=1, bbox={"x0": 3, "y0": 3, "x1": 4, "y1": 4}),
    ]
    findings = check_consistency(RuleContext(application={}, fields=fields, docs=[]))
    assert len(findings) == 1
    finding = findings[0]
    assert finding.rule_id == "X-NAME-001"
    assert len(finding.evidence) == 2
    assert finding.evidence[0]["side_label"] != finding.evidence[1]["side_label"]


def test_org_core_word_conflict():
    fields = [
        FieldRef("employer_name", "application_form", "m1", raw_value="江州云帆科技有限公司", normalized_value="江州云帆科技有限公司"),
        FieldRef("employer_name", "social_security", "m4", raw_value="江州云帆数码科技有限公司", normalized_value="江州云帆数码科技有限公司"),
    ]
    findings = check_consistency(RuleContext(application={}, fields=fields, docs=[]))
    assert any(f.rule_id == "X-ORG-001" for f in findings)


def test_org_suffix_only_is_not_conflict():
    fields = [
        FieldRef("employer_name", "application_form", "m1", raw_value="江州云帆科技有限公司", normalized_value="江州云帆科技有限公司"),
        FieldRef("employer_name", "social_security", "m4", raw_value="江州云帆科技股份有限公司", normalized_value="江州云帆科技股份有限公司"),
    ]
    assert check_consistency(RuleContext(application={}, fields=fields, docs=[])) == []
