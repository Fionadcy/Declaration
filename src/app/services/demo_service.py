"""一键加载演示数据。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..db.init_db import init_db
from ..db.models import Material
from ..db.session import drop_all, session_scope
from . import review_service

MANIFEST = Path("data/demo/manifest.json")


async def load_demo(reset: bool = False) -> list[dict[str, Any]]:
    if reset:
        await drop_all()
        await init_db()
    if not MANIFEST.exists():
        raise FileNotFoundError("演示数据不存在，请先运行 scripts/seed_demo.py")
    scenarios = json.loads(MANIFEST.read_text(encoding="utf-8"))
    summaries: list[dict[str, Any]] = []
    for scenario in scenarios:
        app = await review_service.create_application(
            app_no=scenario["app_no"],
            applicant_id=scenario["applicant_id"],
            applicant_name=scenario["applicant_name"],
            application_date=scenario["application_date"],
        )
        async with session_scope() as session:
            existing = await session.execute(
                select(Material).where(
                    Material.application_id == app.id,
                    Material.version == app.version,
                    Material.is_active.is_(True),
                )
            )
            existing_types = {item.doc_type for item in existing.scalars().all()}
        added = 0
        for document in scenario.get("documents", []):
            if document["doc_type"] in existing_types:
                continue
            path = Path(document["file"])
            if not path.exists():
                continue
            await review_service.add_material(
                app.id,
                doc_type=document["doc_type"],
                filename=path.name,
                data=path.read_bytes(),
                suffix=path.suffix,
            )
            added += 1
        summaries.append(
            {
                "application_id": app.id,
                "app_no": app.app_no,
                "applicant": app.applicant_name,
                "version": app.version,
                "materials_added": added,
                "defects": scenario.get("defects", []),
            }
        )
    return summaries
