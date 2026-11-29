from src.app.parsing.normalizers import (
    amount_case_match,
    chinese_amount_to_number,
    id_checksum_valid,
    luhn_check,
    normalize_id,
    normalize_name,
    normalize_org,
    parse_date,
)


def test_valid_id_checksum():
    assert id_checksum_valid("330106199203151230")
    assert not id_checksum_valid("330106199203151231")


def test_normalize_name_and_id():
    assert normalize_name(" 张 伟 ") == "张伟"
    assert normalize_id("33010619920315123x") == "33010619920315123X"


def test_chinese_amount():
    assert chinese_amount_to_number("叁万元整") == 30000
    assert chinese_amount_to_number("壹万贰仟元整") == 12000
    assert chinese_amount_to_number("伍万元整") == 50000


def test_amount_case_match():
    assert amount_case_match("叁万元整", "30000.00")
    assert not amount_case_match("伍万元整", "30000.00")


def test_org_normalization_keeps_core_word():
    assert normalize_org("江州云帆科技有限公司") == "江州云帆科技"
    assert normalize_org("江州云帆科技股份有限公司") == "江州云帆科技"
    assert normalize_org("江州云帆数码科技有限公司") != normalize_org("江州云帆科技有限公司")


def test_luhn_and_dates():
    assert luhn_check("6222020200001234562")
    assert not luhn_check("6222020200001234563")
    assert parse_date("2026年4月15日").isoformat() == "2026-04-15"
    assert parse_date("2026/04/15").isoformat() == "2026-04-15"
    assert parse_date("2018.03.15-2038.03.15").isoformat() == "2018-03-15"
