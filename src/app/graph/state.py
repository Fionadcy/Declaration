"""LangGraph 共享 State。只放可 msgpack 序列化的 JSON 数据。"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AuditState(TypedDict, total=False):
    task_id: str
    application_id: str
    version: int
    user_query: str
    applicant_name: str
    application_date: str
    status: str

    intent: dict[str, Any]
    plan: dict[str, Any]
    plan_hash: str
    state_version: str
    template_id: str
    parse_doc_ids: list[str]
    short_circuit: bool

    materials: list[dict[str, Any]]
    changed_material_ids: list[str]
    parsed_docs: Annotated[list[dict[str, Any]], operator.add]
    extracted_fields: Annotated[list[dict[str, Any]], operator.add]
    findings: Annotated[list[dict[str, Any]], operator.add]
    conflicts: Annotated[list[dict[str, Any]], operator.add]
    doubts: list[dict[str, Any]]
    doubt_explanations: dict[str, Any]
    memory_snapshot: dict[str, Any]
    memory_updates: dict[str, Any]
    human_decisions: dict[str, Any]

    skipped_nodes: Annotated[list[str], operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]

    verdict: str
    report_html: str
    answer: str


def initial_state(
    *,
    task_id: str,
    application_id: str,
    version: int,
    user_query: str,
    applicant_name: str,
    application_date: str,
    materials: list[dict[str, Any]],
    changed_material_ids: list[str],
    memory_snapshot: dict[str, Any],
    status: str = "draft",
) -> AuditState:
    return AuditState(
        task_id=task_id,
        application_id=application_id,
        version=version,
        user_query=user_query,
        applicant_name=applicant_name,
        application_date=application_date,
        status=status,
        materials=materials,
        changed_material_ids=changed_material_ids,
        memory_snapshot=memory_snapshot,
        parsed_docs=[],
        extracted_fields=[],
        findings=[],
        conflicts=[],
        doubts=[],
        doubt_explanations={},
        human_decisions={},
        memory_updates={},
        skipped_nodes=[],
        trace=[],
        errors=[],
    )


def trace_event(node: str, status: str, detail: str = "", **extra: Any) -> dict[str, Any]:
    import time

    return {
        "node": node,
        "status": status,
        "detail": detail,
        "ts": time.time(),
        **extra,
    }
