"""Session-scoped file storage helpers."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote


def sanitize_file_name(raw_name: str | None) -> str:
    """Normalize file name for session-scoped storage."""
    base = Path(str(raw_name or "").strip() or "attachment").name
    safe = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in base)
    safe = safe.strip("._")
    return safe or "attachment"


def sanitize_session_id(raw_session_id: str | None) -> str:
    """Normalize session_id for filesystem use."""
    text = str(raw_session_id or "").strip()
    if not text:
        return "unknown"
    safe = "".join(ch if (ch.isalnum() or ch in {"-", "_"}) else "_" for ch in text)
    return safe or "unknown"


def sanitize_run_id(raw_run_id: str | None) -> str:
    """Normalize run_id for filesystem use."""
    text = str(raw_run_id or "").strip()
    if not text:
        return "unknown"
    safe = "".join(ch if (ch.isalnum() or ch in {"-", "_"}) else "_" for ch in text)
    return safe or "unknown"


def get_session_file_base_dir() -> Path:
    """Return base directory that stores all session artifacts."""
    raw = str(os.getenv("SESSION_FILE_ROOT", "/var/lib/aya/session_files") or "").strip()
    base = Path(raw or "/var/lib/aya/session_files").expanduser()
    if not base.is_absolute():
        base = (Path.cwd() / base).resolve()
    return base


def get_session_file_dir(session_id: str | None) -> Path:
    """Return directory for one session."""
    return (get_session_file_base_dir() / sanitize_session_id(session_id)).resolve()


def get_session_run_file_dir(session_id: str | None, run_id: str | None) -> Path:
    """Return directory for one run under one session."""
    return (get_session_file_dir(session_id) / sanitize_run_id(run_id)).resolve()


def build_chat_attachment_relative_path(
    attachment_id: str | None,
    file_name: str | None,
) -> str:
    """Build relative path for one uploaded chat attachment."""
    return f"uploads/{sanitize_run_id(attachment_id)}/{sanitize_file_name(file_name)}"


def normalize_relative_file_path(raw_path: str | None) -> Path:
    """Convert any incoming path into a safe relative path."""
    text = str(raw_path or "").strip().replace("\\", "/")
    if not text:
        raise ValueError("path 不能为空")
    if text in {".", "./"}:
        return Path(".")
    raw = Path(text)
    parts = [
        part
        for part in raw.parts
        if part not in {"", ".", "..", "/", "\\"}
    ]
    if not parts:
        raise ValueError(f"路径无效: {text}")
    return Path(*parts)


def resolve_session_scoped_path(
    session_id: str | None,
    raw_path: str | None,
    run_id: str | None = None,
) -> tuple[Path, Path, str]:
    """Resolve target path under session directory safely."""
    session_dir = get_session_run_file_dir(session_id, run_id) if str(run_id or "").strip() else get_session_file_dir(session_id)
    relative_path = normalize_relative_file_path(raw_path)
    target = (session_dir / relative_path).resolve()
    session_root = session_dir.resolve()
    if not str(target).startswith(f"{session_root}{os.sep}") and target != session_root:
        raise ValueError(f"路径越界: {raw_path}")
    return target, session_root, relative_path.as_posix()


def build_session_file_download_url(
    session_id: str | None,
    relative_path: str | None,
    run_id: str | None = None,
) -> str:
    """Build API download URL for one generated file."""
    sid = sanitize_session_id(session_id)
    rel = str(relative_path or "").strip()
    rid = sanitize_run_id(run_id) if str(run_id or "").strip() else ""
    if rid:
        return (
            f"/api/files/download?session_id={quote(sid)}&run_id={quote(rid)}"
            f"&path={quote(rel, safe='/')}"
        )
    return f"/api/files/download?session_id={quote(sid)}&path={quote(rel, safe='/')}"
