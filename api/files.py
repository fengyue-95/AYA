"""Session file APIs."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from service.common.session_file_store import (
    build_session_file_download_url,
    get_session_file_dir,
    resolve_session_scoped_path,
    sanitize_session_id,
)

router = APIRouter()


@router.get("/files/download")
def download_session_file(
    session_id: str = Query(..., description="会话 ID"),
    path: str = Query(..., description="会话目录下的相对文件路径"),
):
    """Download one generated file from session-scoped directory."""
    try:
        target, _, _ = resolve_session_scoped_path(session_id, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")

    return FileResponse(
        path=str(target),
        filename=target.name,
        media_type="application/octet-stream",
    )


@router.get("/files/list")
def list_session_files(
    session_id: str = Query(..., description="会话 ID"),
):
    """List all generated files for one session."""
    sid = sanitize_session_id(session_id)
    session_dir = get_session_file_dir(sid)
    if not session_dir.exists() or not session_dir.is_dir():
        return {
            "session_id": sid,
            "base_dir": str(session_dir),
            "count": 0,
            "files": [],
        }

    files: list[dict] = []
    for path in session_dir.rglob("*"):
        if not path.exists() or not path.is_file():
            continue
        relative_path = Path(path).relative_to(session_dir).as_posix()
        files.append(
            {
                "session_id": sid,
                "path": str(path),
                "relative_path": relative_path,
                "name": path.name,
                "size": int(path.stat().st_size),
                "download_url": build_session_file_download_url(sid, relative_path),
            }
        )

    files.sort(key=lambda item: str(item.get("relative_path") or ""))
    return {
        "session_id": sid,
        "base_dir": str(session_dir),
        "count": len(files),
        "files": files,
    }
