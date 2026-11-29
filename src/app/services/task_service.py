"""任务编排：启动图、发布事件、处理 HITL 中断与恢复。"""

from __future__ import annotations

import asyncio
import traceback
from datetime import datetime, timezone

from langgraph.types import Command
from sqlalchemy import select

from ..core.events import event_bus
from ..db.models import Application, Task
from ..db.session import session_scope
from ..graph.builder import get_graph
from ..graph.memory import load_pending_decisions
from ..graph.state import initial_state


async def _set_task_status(task_id: str, status: str, *, verdict: str | None = None, error: str | None = None) -> None:
    async with session_scope() as session:
        task = await session.get(Task, task_id)
        if task:
            task.status = status
            if verdict:
                task.verdict = verdict
            if error:
                task.error = error
            if status in {"finished", "failed"}:
                task.finished_at = datetime.now(timezone.utc)


async def _set_application_status(application_id: str, status: str) -> None:
    async with session_scope() as session:
        application = await session.get(Application, application_id)
        if application:
            application.status = status


async def create_task(application_id: str, user_query: str, changed_ids: list[str] | None = None) -> str:
    async with session_scope() as session:
        application = await session.get(Application, application_id)
        if application is None:
            raise ValueError("申报单不存在")
        task = Task(
            application_id=application_id,
            version=application.version,
            status="queued",
            intent=None,
        )
        session.add(task)
        await session.flush()
        application.current_task_id = task.id
        application.status = "running"
        task_id = task.id
    asyncio.create_task(
        run_graph(
            task_id,
            application_id=application_id,
            version=application.version,
            user_query=user_query,
            applicant_name=application.applicant_name,
            application_date=application.application_date or "",
            changed_ids=changed_ids or [],
        )
    )
    return task_id


async def run_graph(
    task_id: str,
    *,
    application_id: str,
    version: int,
    user_query: str,
    applicant_name: str,
    application_date: str,
    changed_ids: list[str],
) -> None:
    await _set_task_status(task_id, "running")
    await event_bus.publish(task_id, {"type": "run_started", "node": "intake"})
    state = initial_state(
        task_id=task_id,
        application_id=application_id,
        version=version,
        user_query=user_query,
        applicant_name=applicant_name,
        application_date=application_date,
        materials=[],
        changed_material_ids=changed_ids,
        memory_snapshot={},
    )
    try:
        graph = get_graph()
        result = await graph.ainvoke(
            state,
            config={"configurable": {"thread_id": task_id}},
        )
        if result.get("__interrupt__"):
            await _set_task_status(task_id, "awaiting_human")
            await _set_application_status(application_id, "awaiting_human")
            await event_bus.publish(
                task_id,
                {"type": "awaiting_human", "node": "human_review", "doubts": result.get("doubts", [])},
            )
        else:
            await _set_task_status(task_id, "finished", verdict=result.get("verdict"))
            await event_bus.publish(
                task_id,
                {"type": "run_finished", "node": "finalize", "verdict": result.get("verdict")},
            )
    except Exception as exc:  # noqa: BLE001
        await _set_task_status(task_id, "failed", error=str(exc))
        await _set_application_status(application_id, "failed")
        await event_bus.publish(
            task_id,
            {"type": "error", "node": "task", "detail": str(exc), "trace": traceback.format_exc()[-2000:]},
        )


async def resume_task(task_id: str) -> dict:
    async with session_scope() as session:
        task = await session.get(Task, task_id)
        if task is None:
            raise ValueError("任务不存在")
        if task.status != "awaiting_human":
            raise ValueError("任务不在等待人工复核状态")
        decisions = await load_pending_decisions(session, task.application_id)
    graph = get_graph()
    try:
        result = await graph.ainvoke(
            Command(resume=decisions),
            config={"configurable": {"thread_id": task_id}},
        )
    except Exception as exc:  # noqa: BLE001
        await _set_task_status(task_id, "failed", error=str(exc))
        raise
    if result.get("__interrupt__"):
        await _set_task_status(task_id, "awaiting_human")
        await _set_application_status(task.application_id, "awaiting_human")
    else:
        await _set_task_status(task_id, "finished", verdict=result.get("verdict"))
        await event_bus.publish(
            task_id,
            {"type": "run_finished", "node": "finalize", "verdict": result.get("verdict")},
        )
    return result


async def latest_task(application_id: str) -> Task | None:
    async with session_scope() as session:
        result = await session.execute(
            select(Task)
            .where(Task.application_id == application_id)
            .order_by(Task.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()
