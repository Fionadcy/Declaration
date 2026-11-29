"""申请人记忆：intake 只读加载，finalize 单写者写回。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ApplicantMemory, Doubt, ReviewAction


async def load_memory(session: AsyncSession, applicant_id: str) -> dict[str, Any]:
    row = await session.get(ApplicantMemory, applicant_id)
    if row is None:
        return {"org_aliases": {}, "prior_decisions": [], "summary": ""}
    facts = row.facts_json or {}
    return {
        "org_aliases": facts.get("org_aliases", {}),
        "prior_decisions": facts.get("prior_decisions", []),
        "summary": row.summary or "",
        "last_application_id": row.last_application_id,
    }


async def build_memory_updates(
    session: AsyncSession,
    *,
    applicant_id: str,
    application_id: str,
    doubts: list[dict[str, Any]],
    decisions: dict[str, Any],
) -> dict[str, Any]:
    previous = await session.get(ApplicantMemory, applicant_id)
    facts = dict(previous.facts_json or {}) if previous else {}
    aliases = dict(facts.get("org_aliases", {}))
    for doubt in doubts:
        if doubt.get("category") != "consistency":
            continue
        if decisions.get(doubt.get("stable_id"), {}).get("action") not in {"accept", "dismiss"}:
            continue
        for evidence in doubt.get("evidence", []):
            text = evidence.get("source_text") or ""
            if "单位" in str(doubt.get("title", "")) and text:
                aliases[text] = text
    facts["org_aliases"] = aliases
    facts["prior_decisions"] = [
        {"doubt_id": key, **value} for key, value in decisions.items()
    ][-20:]
    summary = f"最近一次申报 {application_id}，记录 {len(decisions)} 条人工裁决。"
    if previous is None:
        previous = ApplicantMemory(applicant_id=applicant_id)
        session.add(previous)
    previous.facts_json = facts
    previous.last_application_id = application_id
    previous.summary = summary
    return {"org_aliases": aliases, "summary": summary}


async def load_pending_decisions(session: AsyncSession, application_id: str) -> dict[str, Any]:
    """按疑点稳定 ID 返回待恢复裁决，供 finalize 与记忆使用。"""
    result = await session.execute(
        select(ReviewAction, Doubt)
        .join(Doubt, ReviewAction.doubt_id == Doubt.id)
        .where(ReviewAction.application_id == application_id)
    )
    decisions: dict[str, Any] = {}
    for action, doubt in result.all():
        decisions[doubt.stable_id] = {
            "action": action.action,
            "note": action.note or "",
            "actor": action.actor,
        }
    return decisions


async def load_open_doubts(session: AsyncSession, application_id: str, version: int) -> list[dict[str, Any]]:
    result = await session.execute(
        select(Doubt).where(Doubt.application_id == application_id, Doubt.version == version)
    )
    doubts = []
    for row in result.scalars().all():
        doubts.append(
            {
                "stable_id": row.stable_id,
                "severity": row.severity,
                "status": row.status,
                "title": row.title,
                "description": row.description,
                "suggestion": row.suggestion,
                "evidence": row.evidence_json or [],
            }
        )
    return doubts
