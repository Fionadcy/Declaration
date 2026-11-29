"""本地文件存储。所有路径由服务端拼接，拒绝客户端传入路径。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from ..config import settings

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


def _check(part: str) -> str:
    if not part or not _SAFE_ID.match(part):
        raise ValueError(f"非法路径片段: {part!r}")
    return part


def _atomic_write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return path


def save_upload(
    application_id: str,
    material_id: str,
    version: int,
    data: bytes,
    suffix: str = ".pdf",
) -> Path:
    _check(application_id)
    _check(material_id)
    if not suffix.startswith(".") or not _SAFE_ID.match(suffix[1:]):
        raise ValueError(f"非法文件后缀: {suffix!r}")
    path = settings.upload_dir / application_id / material_id / f"v{int(version)}{suffix}"
    return _atomic_write(path, data)


def save_page(material_id: str, page: int, data: bytes, *, redacted: bool = False) -> Path:
    _check(material_id)
    suffix = f"{int(page):04d}.redacted.png" if redacted else f"{int(page):04d}.png"
    path = settings.page_dir / material_id / suffix
    return _atomic_write(path, data)


def save_crop(doubt_id: str, index: int, data: bytes, *, redacted: bool = False) -> Path:
    _check(doubt_id)
    suffix = f"{int(index):02d}.redacted.png" if redacted else f"{int(index):02d}.png"
    path = settings.crop_dir / doubt_id / suffix
    return _atomic_write(path, data)


def save_report(application_id: str, version: int, html: str) -> Path:
    _check(application_id)
    path = settings.report_dir / application_id / f"pre_review_v{int(version)}.html"
    return _atomic_write(path, html.encode("utf-8"))


def read_bytes(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def resolve_saved(path: str) -> Path:
    """把数据库里保存的绝对/相对路径解析成 Path，并确认在 data 目录内。"""
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = settings.data_dir.parent / candidate
    resolved = candidate.resolve()
    root = settings.data_dir.resolve()
    if not str(resolved).startswith(str(root)):
        raise ValueError("文件路径越界")
    return resolved
