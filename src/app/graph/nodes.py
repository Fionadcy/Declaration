"""LangGraph 节点。节点只读写 State 与 PG，不互相直接调用。"""

from __future__ import annotations

import os
from datetime import date
from functools import lru_cache
from typing import Any

import pymupdf
from langchain_core.runnables import RunnableConfig
from langgraph.types import Send, interrupt
from sqlalchemy import delete, select

from ..core.events import event_bus
from ..core.ids import stable_doubt_id
from ..core.masking import redact_text
from ..db.models import Application, Doubt, ExtractedField, Material, Task
from ..db.session import session_scope
from ..llm.adapters import get_llm
from ..llm.prompts import EXPLAIN_SYSTEM, EXPLAIN_USER, PROMPT_VERSION
from ..parsing.normalizers import parse_date
from ..parsing.pipeline import get_pipeline
from ..rules.engine import RuleEngine
from ..rules.evaluators import DocRef, FieldRef, RuleContext
from ..rules.loader import load_rule_pack
from ..storage.files import read_bytes, resolve_saved
from .intents import classify_intent
from .memory import build_memory_updates, load_memory
from .planner import build_plan
from .state import AuditState, trace_event

SEVERITY_RANK = {"blocker": 0, "major": 1, "minor": 2, "info": 3}


@lru_cache(maxsize=1)
def _rule_pack() -> dict[str, Any]:
    return load_rule_pack()


def _engine() -> RuleEngine:
    return RuleEngine(_rule_pack())


def _task_id(config: dict[str, Any] | None) -> str:
    if config:
        return str(config.get("configurable", {}).get("thread_id", ""))
    return ""


async def _emit(task_id: str, event_type: str, node: str, **extra: Any) -> None:
    if task_id:
        await event_bus.publish(
            task_id, {"type": event_type, "node": node, **extra}
        )


def _state_task_id(state: AuditState, config: RunnableConfig | None) -> str:
    """优先用 State 里的 task_id；LangGraph 不一定会把 config 传给节点。"""
    return str(state.get("task_id") or _task_id(config) or "")


def _field_refs(state: AuditState) -> list[FieldRef]:
    refs: list[FieldRef] = []
    for item in state.get("extracted_fields", []):
        refs.append(
            FieldRef(
                field_name=str(item.get("field_name", "")),
                doc_type=str(item.get("doc_type", "")),
                material_id=str(item.get("material_id", "")),
                raw_value=item.get("raw_value"),
                normalized_value=item.get("normalized_value"),
                page=int(item.get("page", 1) or 1),
                bbox=item.get("bbox"),
                confidence=item.get("confidence"),
                source_text=item.get("source_text"),
                source_type=str(item.get("source_type", "native")),
            )
        )
    return refs


def _doc_refs(state: AuditState) -> list[DocRef]:
    parsed = {str(item.get("material_id")): item for item in state.get("parsed_docs", [])}
    refs: list[DocRef] = []
    for material in state.get("materials", []):
        item = parsed.get(str(material.get("id")), {})
        refs.append(
            DocRef(
                material_id=str(material.get("id")),
                doc_type=str(material.get("doc_type")),
                page_count=int(item.get("page_count", material.get("page_count", 0)) or 0),
                parse_status=str(item.get("status", material.get("parse_status", "pending"))),
                size=int(material.get("size", 0) or 0),
                quality=list(item.get("quality", []) or []),
                chain=list(item.get("chain", []) or []),
            )
        )
    return refs


def _ctx(
    state: AuditState,
    *,
    fields: list[FieldRef] | None = None,
    docs: list[DocRef] | None = None,
) -> RuleContext:
    application_date = parse_date(state.get("application_date")) or date.today()
    return RuleContext(
        application={"application_date": state.get("application_date")},
        fields=fields if fields is not None else _field_refs(state),
        docs=docs if docs is not None else _doc_refs(state),
        memory=state.get("memory_snapshot", {}) or {},
        as_of_date=application_date,
    )


def _send_payload(state: AuditState, material: dict[str, Any], skip: bool) -> dict[str, Any]:
    return {
        "task_id": state.get("task_id", ""),
        "application_id": state["application_id"],
        "material": material,
        "rule_version": state.get("plan", {}).get("rule_version", "2026.1"),
        "prompt_version": PROMPT_VERSION,
        "model_id": get_llm().model,
        "skip": skip,
        "cached_parse": material.get("cached_parse"),
        "cached_fields": material.get("cached_fields", []),
    }


async def intake_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    application_id = state["application_id"]
    changed = list(state.get("changed_material_ids", []) or [])
    expected_cache = f"{{sha}}:{PROMPT_VERSION}:{get_llm().model}"
    async with session_scope() as session:
        application = await session.get(Application, application_id)
        if application is None:
            raise ValueError(f"申报单不存在: {application_id}")
        result = await session.execute(
            select(Material)
            .where(
                Material.application_id == application_id,
                Material.is_active.is_(True),
            )
            .order_by(Material.doc_type, Material.version.desc())
        )
        rows: list[Material] = []
        seen_types: set[str] = set()
        for material in result.scalars().all():
            if material.doc_type in seen_types:
                continue
            seen_types.add(material.doc_type)
            rows.append(material)
        memory = await load_memory(session, application.applicant_id)
        materials: list[dict[str, Any]] = []
        parsed_docs: list[dict[str, Any]] = []
        cached_fields: list[dict[str, Any]] = []
        for row in rows:
            path = resolve_saved(row.file_path)
            size = os.path.getsize(path) if path.exists() else 0
            try:
                with pymupdf.open(path) as doc:
                    pages = doc.page_count
            except Exception:  # noqa: BLE001
                pages = 0
            material = {
                "id": row.id,
                "doc_type": row.doc_type,
                "file_path": row.file_path,
                "filename": row.filename,
                "sha256": row.sha256,
                "version": row.version,
                "size": size,
                "page_count": pages,
                "parse_status": row.parse_status,
                "cached_ok": row.cached_ok,
                "cache_key": row.cache_key,
                "cached_parse": row.parsed_json,
            }
            expected = expected_cache.format(sha=row.sha256)
            cache_valid = row.cached_ok and row.parsed_json and row.cache_key == expected
            if changed and row.id not in changed and not cache_valid:
                changed.append(row.id)
            if changed and row.id not in changed and cache_valid:
                parsed_docs.append(row.parsed_json)
                field_rows = await session.execute(
                    select(ExtractedField).where(ExtractedField.material_id == row.id)
                )
                for field in field_rows.scalars().all():
                    cached_fields.append(
                        {
                            "field_name": field.field_name,
                            "raw_value": field.raw_value,
                            "normalized_value": field.normalized_value,
                            "doc_type": field.doc_type,
                            "material_id": field.material_id,
                            "page": field.page,
                            "bbox": field.bbox_json,
                            "confidence": field.confidence,
                            "source_text": field.source_text,
                            "source_type": field.source_type,
                        }
                    )
                material["cached_fields"] = [
                    item for item in cached_fields if item["material_id"] == row.id
                ]
            materials.append(material)
        payload = {
            "materials": materials,
            "changed_material_ids": changed,
            "applicant_name": application.applicant_name,
            "application_date": application.application_date
            or (str(application.created_at.date()) if application.created_at else ""),
            "status": application.status,
            "memory_snapshot": memory,
            "parsed_docs": parsed_docs,
            "extracted_fields": cached_fields,
            "trace": [trace_event("intake", "ok", f"材料 {len(materials)} 份")],
        }
        if not payload["application_date"]:
            payload["application_date"] = ""
    await _emit(_state_task_id(state, config), "node_end", "intake", detail=f"materials={len(payload['materials'])}")
    return payload


async def classify_intent_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    verdict = state.get("status", "")
    intent = await classify_intent(
        state.get("user_query", ""),
        status=str(state.get("status", "")),
        verdict=verdict,
        llm=get_llm(),
        rule_version=_rule_pack()["version"],
    )
    await _emit(_state_task_id(state, config), "intent", "classify_intent", intent=intent)
    return {
        "intent": intent,
        "trace": [trace_event("classify_intent", "ok", intent["intent"])],
    }


async def supervisor_plan_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    intent = state.get("intent", {}).get("intent", "ASK")
    materials = state.get("materials", [])
    plan = build_plan(
        intent=intent,
        materials=materials,
        changed_material_ids=state.get("changed_material_ids", []),
        rule_version=_rule_pack()["version"],
        prompt_version=PROMPT_VERSION,
        model_id=get_llm().model,
        doc_hashes={str(m["id"]): str(m.get("sha256", "")) for m in materials},
    )
    if plan:
        await _emit(_state_task_id(state, config), "plan", "supervisor_plan", plan=plan)
    task_id = _state_task_id(state, config)
    state_version = ""
    if plan and task_id:
        import hashlib

        state_version = hashlib.sha256(
            f"{plan.get('plan_hash', '')}:{plan.get('rule_version', '')}".encode("utf-8")
        ).hexdigest()
        async with session_scope() as session:
            task = await session.get(Task, task_id)
            if task:
                task.intent = intent
                task.plan_json = plan
                task.plan_hash = plan.get("plan_hash", "")
                task.state_version = state_version
    return {
        "plan": plan,
        "plan_hash": plan.get("plan_hash", ""),
        "state_version": state_version,
        "template_id": plan.get("template_id", ""),
        "parse_doc_ids": plan.get("parse_doc_ids", []),
        "short_circuit": plan.get("short_circuit", True),
        "trace": [trace_event("supervisor_plan", "ok", plan.get("template_id", "no-plan"))],
    }


async def l1_completeness_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    findings = _engine().evaluate_layer("L1", _ctx(state))
    return {
        "findings": [finding.to_dict() for finding in findings],
        "trace": [trace_event("l1_completeness", "ok", f"findings={len(findings)}")],
    }


def route_after_intent(state: AuditState) -> str:
    intent = state.get("intent", {}).get("intent", "ASK")
    return "supervisor_plan" if intent == "REVIEW" else "answer_query"


def route_after_l1(state: AuditState) -> Any:
    if state.get("intent", {}).get("intent") != "REVIEW":
        return "answer_query"
    has_blocker = any(
        finding.get("severity") == "blocker" for finding in state.get("findings", [])
    )
    if has_blocker and state.get("short_circuit", True):
        return "aggregate_doubts"
    parse_ids = set(state.get("parse_doc_ids", []))
    sends = []
    for material in state.get("materials", []):
        if str(material["id"]) in parse_ids:
            sends.append(Send("parse_document", _send_payload(state, material, skip=False)))
    return sends if sends else "join_parse"


async def parse_document_node(payload: dict[str, Any]) -> dict[str, Any]:
    material = payload["material"]
    if payload.get("skip") and payload.get("cached_parse") and payload.get("cached_fields"):
        return {
            "parsed_docs": [payload["cached_parse"]],
            "extracted_fields": payload["cached_fields"],
            "trace": [trace_event("parse_document", "skipped", material["doc_type"])],
        }
    path = resolve_saved(material["file_path"])
    data = read_bytes(path)
    try:
        result = await get_pipeline().parse(
            material["doc_type"],
            material["id"],
            material["sha256"],
            data,
            rule_version=payload.get("rule_version", "2026.1"),
        )
        doc = result.document.model_dump(mode="json")
        fields = [field.model_dump(mode="json") for field in result.fields]
    except Exception as exc:  # noqa: BLE001
        return {
            "parsed_docs": [
                {
                    "material_id": material["id"],
                    "doc_type": material["doc_type"],
                    "sha256": material["sha256"],
                    "page_count": material.get("page_count", 0),
                    "pages": [],
                    "quality": [],
                    "chain": ["parse_failed"],
                    "status": "failed",
                    "error": str(exc),
                }
            ],
            "extracted_fields": [],
            "errors": [{"node": "parse_document", "error": str(exc)}],
            "trace": [trace_event("parse_document", "failed", str(exc))],
        }
    async with session_scope() as session:
        row = await session.get(Material, material["id"])
        if row:
            row.parsed_json = doc
            row.page_count = int(doc.get("page_count", 0))
            row.quality_json = {"pages": doc.get("quality", [])}
            row.parser_chain_json = doc.get("chain", [])
            row.parse_status = str(doc.get("status", "ok"))
            row.cached_ok = row.parse_status == "ok"
            row.cache_key = f"{material['sha256']}:{payload.get('prompt_version')}:{payload.get('model_id')}"
        await session.execute(delete(ExtractedField).where(ExtractedField.material_id == material["id"]))
        for field in fields:
            session.add(
                ExtractedField(
                    material_id=material["id"],
                    application_id=payload["application_id"],
                    doc_type=field["doc_type"],
                    field_name=field["field_name"],
                    raw_value=field.get("raw_value"),
                    normalized_value=field.get("normalized_value"),
                    page=int(field.get("page", 1) or 1),
                    bbox_json=field.get("bbox"),
                    confidence=field.get("confidence"),
                    source_type=field.get("source_type", "native"),
                    source_text=field.get("source_text"),
                )
            )
    await _emit(
        payload.get("task_id", ""),
        "node_end",
        "parse_document",
        detail=f"{material['doc_type']} chain={doc.get('chain')}",
    )
    return {
        "parsed_docs": [doc],
        "extracted_fields": fields,
        "trace": [trace_event("parse_document", "ok", material["doc_type"], chain=doc.get("chain"))],
    }


async def join_parse_node(state: AuditState) -> dict[str, Any]:
    return {"trace": [trace_event("join_parse", "ok", f"parsed={len(state.get('parsed_docs', []))}")]}


async def l2_quality_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    findings = _engine().evaluate_layer("L2", _ctx(state))
    return {
        "findings": [finding.to_dict() for finding in findings],
        "trace": [trace_event("l2_quality", "ok", f"findings={len(findings)}")],
    }


def route_after_l2(state: AuditState) -> Any:
    parsed = state.get("parsed_docs", [])
    if parsed and all(str(item.get("status")) == "failed" for item in parsed):
        return "aggregate_doubts"
    payload = {
        "task_id": state.get("task_id", ""),
        "fields": state.get("extracted_fields", []),
        "docs": [doc.__dict__ for doc in _doc_refs(state)],
        "memory": state.get("memory_snapshot", {}),
        "application_date": state.get("application_date", ""),
        "template_id": state.get("template_id", "FULL_AUDIT"),
        "rule_version": state.get("plan", {}).get("rule_version", "2026.1"),
    }
    return [
        Send("l3_format", payload),
        Send("l4_eligibility", payload),
        Send("consistency_check", payload),
    ]


def _payload_ctx(payload: dict[str, Any]) -> RuleContext:
    fields = [
        FieldRef(
            field_name=str(item.get("field_name", "")),
            doc_type=str(item.get("doc_type", "")),
            material_id=str(item.get("material_id", "")),
            raw_value=item.get("raw_value"),
            normalized_value=item.get("normalized_value"),
            page=int(item.get("page", 1) or 1),
            bbox=item.get("bbox"),
            confidence=item.get("confidence"),
            source_text=item.get("source_text"),
            source_type=str(item.get("source_type", "native")),
        )
        for item in payload.get("fields", [])
    ]
    docs = [
        DocRef(
            material_id=item["material_id"],
            doc_type=item["doc_type"],
            page_count=int(item.get("page_count", 0) or 0),
            parse_status=str(item.get("parse_status", "pending")),
            size=int(item.get("size", 0) or 0),
            quality=list(item.get("quality", []) or []),
            chain=list(item.get("chain", []) or []),
        )
        for item in payload.get("docs", [])
    ]
    return RuleContext(
        application={"application_date": payload.get("application_date", "")},
        fields=fields,
        docs=docs,
        memory=payload.get("memory", {}) or {},
        as_of_date=parse_date(payload.get("application_date")) or date.today(),
    )


async def l3_format_node(payload: dict[str, Any]) -> dict[str, Any]:
    findings = _engine().evaluate_layer("L3", _payload_ctx(payload))
    return {
        "findings": [finding.to_dict() for finding in findings],
        "trace": [trace_event("l3_format", "ok", f"findings={len(findings)}")],
    }


async def l4_eligibility_node(payload: dict[str, Any]) -> dict[str, Any]:
    findings = _engine().evaluate_layer("L4", _payload_ctx(payload))
    return {
        "findings": [finding.to_dict() for finding in findings],
        "trace": [trace_event("l4_eligibility", "ok", f"findings={len(findings)}")],
    }


async def consistency_node(payload: dict[str, Any]) -> dict[str, Any]:
    findings = _engine().evaluate_consistency(_payload_ctx(payload))
    return {
        "conflicts": [finding.to_dict() for finding in findings],
        "trace": [trace_event("consistency_check", "ok", f"conflicts={len(findings)}")],
    }


async def join_checks_node(state: AuditState) -> dict[str, Any]:
    return {"trace": [trace_event("join_checks", "ok", "checks complete")]}


def _merge_doubts(state: AuditState) -> list[dict[str, Any]]:
    rule_version = state.get("plan", {}).get("rule_version", _rule_pack()["version"])
    merged: dict[str, dict[str, Any]] = {}
    items = list(state.get("findings", [])) + list(state.get("conflicts", []))
    for item in items:
        stable_id = stable_doubt_id(
            str(item.get("rule_id", "")),
            str(item.get("doc_type", "")),
            str(item.get("field", "")),
            str(item.get("normalized_value", "")),
        )
        evidence = []
        for ev in item.get("evidence", []) or []:
            evidence.append({**ev, "source_text": redact_text(ev.get("source_text") or "")})
        if stable_id in merged:
            existing = merged[stable_id]
            existing["evidence"].extend(evidence)
            if SEVERITY_RANK.get(item.get("severity", "info"), 3) < SEVERITY_RANK.get(
                existing.get("severity", "info"), 3
            ):
                existing["severity"] = item.get("severity", "info")
            continue
        merged[stable_id] = {
            "stable_id": stable_id,
            "rule_id": item.get("rule_id", ""),
            "rule_version": rule_version,
            "layer": item.get("layer", ""),
            "category": item.get("category", ""),
            "severity": item.get("severity", "info"),
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "status": "needs_human" if item.get("category") == "consistency" else "open",
            "suggestion": item.get("suggestion", ""),
            "source": item.get("source", "rule"),
            "anchor_precision": item.get("anchor_precision", "bbox"),
            "evidence": evidence,
        }
    return sorted(
        merged.values(),
        key=lambda row: (
            SEVERITY_RANK.get(row["severity"], 3),
            row["layer"],
            row["stable_id"],
        ),
    )


async def aggregate_doubts_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    doubts = _merge_doubts(state)
    async with session_scope() as session:
        await session.execute(
            delete(Doubt).where(
                Doubt.application_id == state["application_id"],
                Doubt.version == state["version"],
            )
        )
        for doubt in doubts:
            session.add(
                Doubt(
                    application_id=state["application_id"],
                    version=state["version"],
                    stable_id=doubt["stable_id"],
                    rule_id=doubt["rule_id"],
                    rule_version=doubt["rule_version"],
                    layer=doubt["layer"],
                    category=doubt["category"],
                    severity=doubt["severity"],
                    title=doubt["title"],
                    description=doubt["description"],
                    status=doubt["status"],
                    suggestion=doubt["suggestion"],
                    source=doubt["source"],
                    anchor_precision=doubt["anchor_precision"],
                    evidence_json=doubt["evidence"],
                )
            )
    await _emit(_state_task_id(state, config), "doubts", "aggregate_doubts", count=len(doubts))
    return {
        "doubts": doubts,
        "trace": [trace_event("aggregate_doubts", "ok", f"doubts={len(doubts)}")],
    }


async def explain_doubts_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    explanations: dict[str, Any] = {}
    llm = get_llm()
    for doubt in state.get("doubts", []):
        if doubt["severity"] not in {"blocker", "major"}:
            continue
        if str(doubt.get("rule_id", "")).startswith("L1-"):
            # 缺件短路不调用外部模型，直接使用规则建议
            explanations[doubt["stable_id"]] = {
                "explanation": doubt["description"],
                "suggestion": doubt.get("suggestion", ""),
            }
            continue
        evidence_text = "\n".join(
            redact_text(item.get("source_text") or "") for item in doubt.get("evidence", [])
        )[:1500]
        try:
            result = await llm.complete_json(
                EXPLAIN_SYSTEM,
                EXPLAIN_USER.format(
                    title=doubt["title"],
                    basis=doubt.get("rule_id", ""),
                    severity=doubt["severity"],
                    description=doubt["description"],
                    evidence=evidence_text or "（无原文）",
                ),
                prompt_version=PROMPT_VERSION,
                rule_version=doubt.get("rule_version", "2026.1"),
                node="explain_doubts",
                max_tokens=500,
                timeout=12,
            )
            explanations[doubt["stable_id"]] = {
                "explanation": str(result.data.get("explanation", "")),
                "suggestion": str(result.data.get("suggestion", "")),
            }
        except Exception:  # noqa: BLE001
            explanations[doubt["stable_id"]] = {
                "explanation": doubt["description"],
                "suggestion": doubt.get("suggestion", ""),
            }
    await _emit(_state_task_id(state, config), "node_end", "explain_doubts", count=len(explanations))
    return {
        "doubt_explanations": explanations,
        "trace": [trace_event("explain_doubts", "ok", f"explanations={len(explanations)}")],
    }


def route_after_aggregate(state: AuditState) -> str:
    doubts = state.get("doubts", [])
    if not doubts:
        return "finalize"
    needs_human = any(
        doubt["severity"] in {"blocker", "major"} or doubt["status"] == "needs_human"
        for doubt in doubts
    )
    return "human_review" if needs_human else "finalize"


async def human_review_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    decisions = interrupt(
        {
            "type": "await_human",
            "application_id": state["application_id"],
            "doubts": state.get("doubts", []),
            "summary": {
                "blocker": sum(1 for d in state.get("doubts", []) if d["severity"] == "blocker"),
                "major": sum(1 for d in state.get("doubts", []) if d["severity"] == "major"),
                "minor": sum(1 for d in state.get("doubts", []) if d["severity"] == "minor"),
            },
        }
    )
    return {
        "human_decisions": decisions if isinstance(decisions, dict) else {},
        "trace": [trace_event("human_review", "resumed", f"decisions={len(decisions or {})}")],
    }


def route_after_review(state: AuditState) -> str:
    return "finalize"


async def finalize_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    decisions = state.get("human_decisions", {}) or {}
    if "decisions" in decisions and isinstance(decisions["decisions"], dict):
        decisions = decisions["decisions"]
    doubts = state.get("doubts", [])
    explanations = state.get("doubt_explanations", {})
    for doubt in doubts:
        decision = decisions.get(doubt["stable_id"], {})
        action = decision.get("action")
        if action in {"accept", "dismiss", "needs_correction"}:
            doubt["status"] = {
                "accept": "accepted",
                "dismiss": "dismissed",
                "needs_correction": "needs_correction",
            }[action]
        explanation = explanations.get(doubt["stable_id"], {})
        if explanation:
            doubt["description"] = (
                doubt["description"] + "\n\nAI 解释：" + explanation.get("explanation", "")
            )
            if explanation.get("suggestion"):
                doubt["suggestion"] = explanation["suggestion"]

    open_blockers = [
        d for d in doubts if d["severity"] == "blocker" and d["status"] not in {"dismissed", "accepted"}
    ]
    accepted_blockers = [
        d for d in doubts if d["severity"] == "blocker" and d["status"] == "accepted"
    ]
    dismissed_blockers = [
        d for d in doubts if d["severity"] == "blocker" and d["status"] == "dismissed"
    ]
    needs_correction = any(d["status"] == "needs_correction" for d in doubts)
    if needs_correction or open_blockers or accepted_blockers:
        verdict = "needs_correction"
    elif dismissed_blockers:
        verdict = "pass"
    elif any(d["severity"] == "major" and d["status"] not in {"dismissed", "accepted"} for d in doubts):
        verdict = "manual_review"
    else:
        verdict = "pass"

    task_id = _state_task_id(state, config)
    async with session_scope() as session:
        for doubt in doubts:
            result = await session.execute(
                select(Doubt).where(
                    Doubt.application_id == state["application_id"],
                    Doubt.version == state["version"],
                    Doubt.stable_id == doubt["stable_id"],
                )
            )
            row = result.scalar_one_or_none()
            if row:
                row.status = doubt["status"]
                row.description = doubt["description"]
                row.suggestion = doubt["suggestion"]
        application = await session.get(Application, state["application_id"])
        if application:
            application.status = verdict
            application.verdict = verdict
        task = await session.get(Task, task_id) if task_id else None
        if task:
            task.status = "finished"
            task.verdict = verdict
            task.trace_json = state.get("trace", [])
        memory_updates = await build_memory_updates(
            session,
            applicant_id=application.applicant_id if application else "",
            application_id=state["application_id"],
            doubts=doubts,
            decisions=decisions,
        )
    from ..services.report_service import render_report

    report_html = render_report(state, doubts, verdict)
    await _emit(task_id, "done", "finalize", verdict=verdict)
    return {
        "verdict": verdict,
        "report_html": report_html,
        "memory_updates": memory_updates,
        "trace": [trace_event("finalize", "ok", verdict)],
    }


async def answer_query_node(state: AuditState, config: RunnableConfig | None = None) -> dict[str, Any]:
    async with session_scope() as session:
        application = await session.get(Application, state["application_id"])
        result = await session.execute(
            select(Doubt).where(Doubt.application_id == state["application_id"])
        )
        doubts = list(result.scalars().all())
    if state.get("intent", {}).get("intent") == "STATUS":
        answer = f"申报单 {application.app_no if application else ''} 当前状态：{application.status if application else '未知'}。"
    elif doubts:
        lines = [f"- [{d.severity}] {d.title}：{d.description}" for d in doubts[:10]]
        answer = "当前疑点：\n" + "\n".join(lines)
    else:
        answer = "当前没有疑点记录。"
    return {
        "answer": answer,
        "trace": [trace_event("answer_query", "ok", "deterministic")],
    }
