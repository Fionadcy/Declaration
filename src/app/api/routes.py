"""FastAPI 路由：登录、申报单、材料、预审任务、SSE、疑点、证据、报告、审计。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sse_starlette.sse import EventSourceResponse

from ..config import settings
from ..core.audit import record_audit
from ..core.cost import summarize
from ..core.events import event_bus
from ..core.security import Role, create_access_token, verify_password
from ..db.models import Application, AuditLog, Doubt, Material, User
from ..db.session import session_scope
from ..rules.consistency import CONSISTENCY_RULES
from ..rules.loader import load_rule_pack
from ..services import demo_service, ops_service, review_service, task_service
from ..services.report_service import render_report
from .deps import get_current_user, require_roles

router = APIRouter(prefix="/api")


class LoginBody(BaseModel):
    username: str
    password: str


class ApplicationBody(BaseModel):
    app_no: str
    applicant_id: str
    applicant_name: str
    application_date: str


class ReviewBody(BaseModel):
    query: str = Field(default="帮我预审这份人才补贴申请")


class DecisionBody(BaseModel):
    action: str
    note: str = ""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _application_dict(
    app: Application,
    *,
    material_count: int | None = None,
    doubt_count: int | None = None,
) -> dict[str, Any]:
    data = {
        "id": app.id,
        "app_no": app.app_no,
        "applicant_id": app.applicant_id,
        "applicant_name": app.applicant_name,
        "application_date": app.application_date,
        "version": app.version,
        "status": app.status,
        "verdict": app.verdict,
        "current_task_id": app.current_task_id,
        "created_at": _iso(app.created_at),
    }
    if material_count is not None:
        data["material_count"] = material_count
    if doubt_count is not None:
        data["doubt_count"] = doubt_count
    return data


def _material_dict(material: Material) -> dict[str, Any]:
    return {
        "id": material.id,
        "doc_type": material.doc_type,
        "filename": material.filename,
        "version": material.version,
        "parse_status": material.parse_status,
        "page_count": material.page_count,
        "sha256": material.sha256[:12],
    }


@router.get("/meta")
async def meta() -> dict[str, Any]:
    pack = load_rule_pack()
    return {
        "app": settings.app_name,
        "env": settings.app_env,
        "mode": settings.external_mode.value,
        "rule_version": pack.get("version", ""),
        "rule_hash": pack.get("hash", "")[:12],
        "model": settings.deepseek_model,
        "ocr_provider": settings.ocr_provider,
    }


@router.post("/auth/login")
async def login(body: LoginBody) -> dict[str, Any]:
    async with session_scope() as session:
        result = await session.execute(select(User).where(User.username == body.username))
        user = result.scalar_one_or_none()
        if user is None or not verify_password(body.password, user.password_hash):
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        token = create_access_token(user.username, user.role)
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": user.role,
            "display_name": user.display_name,
        }


@router.get("/auth/me")
async def me(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return user


@router.post("/applications")
async def create_application(
    body: ApplicationBody,
    user: dict[str, str] = Depends(require_roles(Role.applicant, Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    app = await review_service.create_application(
        app_no=body.app_no,
        applicant_id=body.applicant_id,
        applicant_name=body.applicant_name,
        application_date=body.application_date,
    )
    return _application_dict(app)


@router.get("/applications")
async def list_applications(
    user: dict[str, str] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    async with session_scope() as session:
        result = await session.execute(select(Application).order_by(Application.created_at.desc()))
        rows = list(result.scalars().all())
        output = []
        for app in rows:
            material_count = await session.scalar(
                select(func.count())
                .select_from(Material)
                .where(Material.application_id == app.id, Material.is_active.is_(True))
            )
            doubt_count = await session.scalar(
                select(func.count())
                .select_from(Doubt)
                .where(Doubt.application_id == app.id, Doubt.version == app.version)
            )
            output.append(
                _application_dict(
                    app,
                    material_count=int(material_count or 0),
                    doubt_count=int(doubt_count or 0),
                )
            )
        return output


@router.get("/applications/{application_id}")
async def get_application(
    application_id: str,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    async with session_scope() as session:
        app = await session.get(Application, application_id)
        if app is None:
            raise HTTPException(status_code=404, detail="申报单不存在")
        materials = await review_service.list_materials(application_id, app.version)
        doubts = await review_service.list_doubts(application_id, app.version)
        return {
            "application": _application_dict(app),
            "materials": [_material_dict(item) for item in materials],
            "doubts": [review_service.doubt_to_dict(item) for item in doubts],
        }


@router.post("/applications/{application_id}/materials")
async def upload_material(
    application_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    user: dict[str, str] = Depends(require_roles(Role.applicant, Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    data = await file.read()
    if len(data) > settings.upload_max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过大小限制")
    suffix = Path(file.filename or "upload.pdf").suffix.lower() or ".pdf"
    if suffix not in {".pdf", ".png", ".jpg", ".jpeg"}:
        raise HTTPException(status_code=400, detail="仅支持 PDF/PNG/JPG")
    material = await review_service.add_material(
        application_id,
        doc_type=doc_type,
        filename=file.filename or f"{doc_type}{suffix}",
        data=data,
        suffix=suffix,
    )
    return _material_dict(material)


@router.post("/applications/{application_id}/materials/{material_id}/replace")
async def replace_material(
    application_id: str,
    material_id: str,
    file: UploadFile = File(...),
    user: dict[str, str] = Depends(require_roles(Role.applicant, Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    data = await file.read()
    suffix = Path(file.filename or "upload.pdf").suffix.lower() or ".pdf"
    material, version = await review_service.replace_material(
        application_id,
        material_id,
        filename=file.filename or f"replacement{suffix}",
        data=data,
        suffix=suffix,
    )
    task_id = await task_service.create_task(
        application_id,
        "材料补正后请做增量复核",
        changed_ids=[material.id],
    )
    return {"material": _material_dict(material), "version": version, "task_id": task_id}


@router.post("/applications/{application_id}/review")
async def start_review(
    application_id: str,
    body: ReviewBody,
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    task_id = await task_service.create_task(application_id, body.query)
    return {"task_id": task_id}


@router.get("/tasks/{task_id}/events")
async def task_events(
    task_id: str,
    request: Request,
    user: dict[str, str] = Depends(get_current_user),
):
    async def stream():
        async for event in event_bus.subscribe(task_id):
            yield {
                "event": str(event.get("type", "message")),
                "data": json.dumps(event, ensure_ascii=False),
            }

    return EventSourceResponse(stream())


@router.post("/tasks/{task_id}/resume")
async def resume(
    task_id: str,
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    try:
        result = await task_service.resume_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "resumed", "verdict": result.get("verdict")}


@router.get("/applications/{application_id}/doubts")
async def list_doubts(
    application_id: str,
    version: int | None = None,
    user: dict[str, str] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    doubts = await review_service.list_doubts(application_id, version)
    return [review_service.doubt_to_dict(item) for item in doubts]


@router.post("/doubts/{doubt_id}/decision")
async def decide(
    doubt_id: str,
    body: DecisionBody,
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    doubt = await review_service.decide_doubt(
        doubt_id, action=body.action, note=body.note, actor=user["username"]
    )
    async with session_scope() as session:
        await record_audit(
            session,
            actor=user["username"],
            role=user["role"],
            action="doubt_decision",
            resource=doubt_id,
            detail=f"{body.action}: {body.note}",
        )
    return {"id": doubt.id, "status": doubt.status}


def _evidence_file(doubt: Doubt, index: int, *, reveal: bool) -> tuple[Path, dict[str, Any]]:
    evidence = doubt.evidence_json or []
    if index < 0 or index >= len(evidence):
        raise HTTPException(status_code=404, detail="证据不存在")
    item = evidence[index]
    material_id = item.get("material_id")
    page = int(item.get("page") or 1)
    if not material_id:
        raise HTTPException(status_code=404, detail="证据缺少材料")
    name = f"{page:04d}.png" if reveal else f"{page:04d}.redacted.png"
    path = settings.page_dir / str(material_id) / name
    if not path.exists():
        fallback = settings.page_dir / str(material_id) / f"{page:04d}.png"
        path = fallback if reveal and fallback.exists() else path
    if not path.exists():
        raise HTTPException(status_code=404, detail="证据图像未生成")
    return path, item


@router.get("/doubts/{doubt_id}/evidence/{index}")
async def evidence(
    doubt_id: str,
    index: int,
    user: dict[str, str] = Depends(get_current_user),
):
    async with session_scope() as session:
        doubt = await session.get(Doubt, doubt_id)
        if doubt is None:
            raise HTTPException(status_code=404, detail="疑点不存在")
        path, _ = _evidence_file(doubt, index, reveal=False)
    return FileResponse(path)


@router.post("/doubts/{doubt_id}/evidence/{index}/reveal")
async def reveal_evidence(
    doubt_id: str,
    index: int,
    reason: str = "",
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
):
    async with session_scope() as session:
        doubt = await session.get(Doubt, doubt_id)
        if doubt is None:
            raise HTTPException(status_code=404, detail="疑点不存在")
        path, item = _evidence_file(doubt, index, reveal=True)
        await record_audit(
            session,
            actor=user["username"],
            role=user["role"],
            action="reveal_field",
            resource=f"{doubt_id}#{index}",
            detail=f"page={item.get('page')} reason={reason or '未填写'}",
        )
    return FileResponse(path)


@router.get("/applications/{application_id}/report", response_class=HTMLResponse)
async def report(
    application_id: str,
    user: dict[str, str] = Depends(get_current_user),
) -> str:
    async with session_scope() as session:
        app = await session.get(Application, application_id)
        if app is None:
            raise HTTPException(status_code=404, detail="申报单不存在")
        doubts = await review_service.list_doubts(application_id, app.version)
        path = settings.report_dir / application_id / f"pre_review_v{app.version}.html"
        if path.exists():
            return path.read_text(encoding="utf-8")
        state = {
            "application_id": application_id,
            "applicant_name": app.applicant_name,
            "version": app.version,
        }
        return render_report(state, [review_service.doubt_to_dict(d) for d in doubts], app.verdict or "manual_review")


@router.get("/tasks/{task_id}/trace")
async def task_trace(
    task_id: str,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    task = await review_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": task.id,
        "status": task.status,
        "intent": task.intent,
        "plan": task.plan_json,
        "plan_hash": task.plan_hash,
        "verdict": task.verdict,
        "trace": task.trace_json or [],
        "cost": task.cost_json or {},
    }


@router.get("/tasks/{task_id}")
async def task_detail(
    task_id: str,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    task = await review_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": task.id,
        "application_id": task.application_id,
        "status": task.status,
        "verdict": task.verdict,
        "intent": task.intent,
        "plan": task.plan_json,
        "plan_hash": task.plan_hash,
        "error": task.error,
    }


@router.get("/rules")
async def rule_catalog(
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    pack = load_rule_pack()
    rules = [
        {key: value for key, value in rule.items() if not key.startswith("_")}
        for rule in pack.get("rules", [])
    ]
    rules.extend(CONSISTENCY_RULES)
    return {"version": pack.get("version", ""), "hash": pack.get("hash", ""), "rules": rules}


@router.get("/doubts")
async def list_all_doubts(
    severity: str | None = None,
    status: str | None = None,
    application_id: str | None = None,
    limit: int = 200,
    user: dict[str, str] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    async with session_scope() as session:
        stmt = select(Doubt, Application).join(Application, Doubt.application_id == Application.id)
        if severity:
            stmt = stmt.where(Doubt.severity == severity)
        if status:
            stmt = stmt.where(Doubt.status == status)
        if application_id:
            stmt = stmt.where(Doubt.application_id == application_id)
        stmt = stmt.order_by(Doubt.created_at.desc()).limit(max(1, min(limit, 500)))
        rows = (await session.execute(stmt)).all()
        return [
            {
                **review_service.doubt_to_dict(doubt),
                "application_id": application.id,
                "app_no": application.app_no,
                "applicant_name": application.applicant_name,
            }
            for doubt, application in rows
        ]


@router.get("/services/status")
async def services_status(
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    return await ops_service.service_status()


@router.post("/services/probe")
async def services_probe(
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    return await ops_service.probe_services()


@router.get("/costs/summary")
async def costs_summary(
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    return summarize()


@router.get("/audit")
async def audit(
    user: dict[str, str] = Depends(require_roles(Role.admin, Role.reviewer)),
) -> list[dict[str, Any]]:
    async with session_scope() as session:
        result = await session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(200))
        return [
            {
                "id": row.id,
                "actor": row.actor,
                "role": row.role,
                "action": row.action,
                "resource": row.resource,
                "detail": row.detail,
                "created_at": _iso(row.created_at),
            }
            for row in result.scalars().all()
        ]


@router.post("/demo/load")
async def load_demo(
    reset: bool = False,
    user: dict[str, str] = Depends(require_roles(Role.reviewer, Role.admin)),
) -> dict[str, Any]:
    summaries = await demo_service.load_demo(reset=reset)
    return {"applications": summaries}
