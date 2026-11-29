"""有界计划：只在 REVIEW 分支生成三个字段的 PlanSpec，并计算 plan_hash。"""

from __future__ import annotations

import hashlib
from typing import Any

from ..core.ids import canonical_json


def build_plan(
    *,
    intent: str,
    materials: list[dict[str, Any]],
    changed_material_ids: list[str],
    rule_version: str,
    prompt_version: str,
    model_id: str,
    doc_hashes: dict[str, str],
) -> dict[str, Any]:
    if intent != "REVIEW":
        return {}
    incremental = bool(changed_material_ids)
    template = "INCREMENTAL_AUDIT" if incremental else "FULL_AUDIT"
    material_ids = [str(item.get("id")) for item in materials]
    parse_ids = list(changed_material_ids) if incremental else material_ids
    parse_ids = [item for item in parse_ids if item in material_ids]
    plan = {
        "template_id": template,
        "parse_doc_ids": parse_ids,
        "short_circuit": True,
        "rule_version": rule_version,
    }
    hash_payload = {
        "plan": plan,
        "rule_version": rule_version,
        "prompt_version": prompt_version,
        "model_id": model_id,
        "doc_hashes": doc_hashes,
    }
    plan["plan_hash"] = hashlib.sha256(canonical_json(hash_payload).encode("utf-8")).hexdigest()
    return plan
