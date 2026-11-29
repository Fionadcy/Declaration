"""申报单、材料、疑点裁决与报告的应用服务。"""

from __future__ import annotations

from typing import Any

import pymupdf
from sqlalchemy import select

from ..core.ids import sha256_bytes
from ..core.masking import redact_text
from ..db.models import Application, Doubt, Material, ReviewAction, Task
from ..db.session import session_scope
from ..storage.files import save_upload


async def create_application(
    *,
    app_no: str,
    applicant_id: str,
    applicant_name: str,
    application_date: str,
    scenario: str = "talent_subsidy",
) -> Application:
    async with session_scope() as session:
        existing = await session.execute(select(Application).where(Application.app_no == app_no))
        application = existing.scalar_one_or_none()
        if application:
            return application
        application = Application(
            app_no=app_no,
            applicant_id=applicant_id,
            applicant_name=applicant_name,
            application_date=application_date,
            scenario=scenario,
            version=1,
            status="draft",
        )
        session.add(application)
        await session.flush()
        return application


async def add_material(
    application_id: str,
    *,
    doc_type: str,
    filename: str,
    data: bytes,
    suffix: str = ".pdf",
) -> Material:
    digest = sha256_bytes(data)
    async with session_scope() as session:
        application = await session.get(Application, application_id)
        if application is None:
            raise ValueError("申报单不存在")
        page_count = 0
        if suffix.lower() == ".pdf":
            try:
                with pymupdf.open(stream=data, filetype="pdf") as doc:
                    page_count = doc.page_count
            except Exception:  # noqa: BLE001
                page_count = 0
        else:
            page_count = 1
        material = Material(
            application_id=application_id,
            doc_type=doc_type,
            filename=filename,
            file_path="",
            sha256=digest,
            version=application.version,
            parse_status="pending",
            page_count=page_count,
        )
        session.add(material)
        await session.flush()
        path = save_upload(application_id, material.id, application.version, data, suffix=suffix)
        material.file_path = str(path)
        return material


async def replace_material(
    application_id: str,
    material_id: str,
    *,
    filename: str,
    data: bytes,
    suffix: str = ".pdf",
) -> tuple[Material, int]:
    digest = sha256_bytes(data)
    async with session_scope() as session:
        application = await session.get(Application, application_id)
        old = await session.get(Material, material_id)
        if application is None or old is None:
            raise ValueError("申报单或材料不存在")
        old.is_active = False
        new_version = application.version + 1
        application.version = new_version
        page_count = 0
        if suffix.lower() == ".pdf":
            try:
                with pymupdf.open(stream=data, filetype="pdf") as doc:
                    page_count = doc.page_count
            except Exception:  # noqa: BLE001
                page_count = 0
        else:
            page_count = 1
        material = Material(
            application_id=application_id,
            doc_type=old.doc_type,
            filename=filename,
            file_path="",
            sha256=digest,
            version=new_version,
            parse_status="pending",
            page_count=page_count,
        )
        session.add(material)
        await session.flush()
        path = save_upload(application_id, material.id, new_version, data, suffix=suffix)
        material.file_path = str(path)
        return material, new_version


async def list_doubts(application_id: str, version: int | None = None) -> list[Doubt]:
    async with session_scope() as session:
        if version is None:
            application = await session.get(Application, application_id)
            version = application.version if application else 1
        query = select(Doubt).where(
            Doubt.application_id == application_id,
            Doubt.version == version,
        )
        result = await session.execute(query.order_by(Doubt.severity, Doubt.layer, Doubt.stable_id))
        return list(result.scalars().all())


async def decide_doubt(
    doubt_id: str,
    *,
    action: str,
    note: str,
    actor: str,
) -> Doubt:
    status_map = {
        "accept": "accepted",
        "dismiss": "dismissed",
        "needs_correction": "needs_correction",
    }
    if action not in status_map:
        raise ValueError("非法裁决动作")
    async with session_scope() as session:
        doubt = await session.get(Doubt, doubt_id)
        if doubt is None:
            raise ValueError("疑点不存在")
        doubt.status = status_map[action]
        session.add(
            ReviewAction(
                application_id=doubt.application_id,
                doubt_id=doubt.id,
                actor=actor,
                action=action,
                note=note,
            )
        )
        return doubt


async def get_application(application_id: str) -> Application | None:
    async with session_scope() as session:
        return await session.get(Application, application_id)


async def get_task(task_id: str) -> Task | None:
    async with session_scope() as session:
        return await session.get(Task, task_id)


async def list_materials(application_id: str, version: int | None = None) -> list[Material]:
    """返回每个 doc_type 的最新活跃材料；未替换的材料保留旧版本。"""
    async with session_scope() as session:
        result = await session.execute(
            select(Material)
            .where(
                Material.application_id == application_id,
                Material.is_active.is_(True),
            )
            .order_by(Material.doc_type, Material.version.desc())
        )
        latest: dict[str, Material] = {}
        for material in result.scalars().all():
            latest.setdefault(material.doc_type, material)
        return list(latest.values())


def doubt_to_dict(doubt: Doubt) -> dict[str, Any]:
    return {
        "id": doubt.id,
        "stable_id": doubt.stable_id,
        "rule_id": doubt.rule_id,
        "layer": doubt.layer,
        "category": doubt.category,
        "severity": doubt.severity,
        "title": doubt.title,
        "description": doubt.description,
        "status": doubt.status,
        "suggestion": doubt.suggestion,
        "anchor_precision": doubt.anchor_precision,
        "evidence": [
            {
                **item,
                "source_text": redact_text(item.get("source_text") or ""),
            }
            for item in (doubt.evidence_json or [])
        ],
        "version": doubt.version,
    }
