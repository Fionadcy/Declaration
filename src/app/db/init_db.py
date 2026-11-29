"""建表与演示账号初始化。唯一入口，main.py 只调用这里。"""

from __future__ import annotations

from sqlalchemy import select

from ..core.security import hash_password
from .models import User
from .session import create_all, session_scope

DEMO_USERS = [
    ("applicant", "申报人 张伟", "applicant", "demo123"),
    ("reviewer", "审核员 王敏", "reviewer", "demo123"),
    ("admin", "管理员", "admin", "demo123"),
]


async def init_db() -> None:
    await create_all()
    async with session_scope() as session:
        for username, display_name, role, password in DEMO_USERS:
            result = await session.execute(select(User).where(User.username == username))
            if result.scalar_one_or_none() is None:
                session.add(
                    User(
                        username=username,
                        display_name=display_name,
                        role=role,
                        password_hash=hash_password(password),
                    )
                )
