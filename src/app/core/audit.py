"""访问与解密审计。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditLog


async def record_audit(
    session: AsyncSession,
    *,
    actor: str,
    role: str,
    action: str,
    resource: str | None = None,
    detail: str | None = None,
    request: Any | None = None,
) -> None:
    if request is not None:
        client = getattr(request, "client", None)
        if client is not None:
            detail = f"{detail or ''} ip={getattr(client, 'host', '')}".strip()
    session.add(
        AuditLog(
            actor=actor or "unknown",
            role=role or "",
            action=action,
            resource=resource,
            detail=detail,
        )
    )
