"""Session file APIs."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import BackgroundTasks
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from service.common.session_file_store import (
    build_session_file_download_url,
    get_session_file_dir,
    get_session_run_file_dir,
    resolve_session_scoped_path,
    sanitize_run_id,
    sanitize_session_id,
)

router = APIRouter()


def _cleanup_temp_file(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


@router.get("/files/download")
def download_session_file(
    session_id: str = Query(..., description="会话 ID"),
    run_id: str | None = Query(default=None, description="运行 ID（可选）"),
    path: str = Query(..., description="会话目录下的相对文件路径"),
):
    """Download one generated file from session-scoped directory."""
    try:
        rid = str(run_id or "").strip() or None
        target, _, _ = resolve_session_scoped_path(session_id, path, run_id=rid)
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
    run_id: str | None = Query(default=None, description="运行 ID（可选）"),
):
    """List all generated files for one session."""
    sid = sanitize_session_id(session_id)
    rid = str(run_id or "").strip()
    target_dir = get_session_run_file_dir(sid, rid) if rid else get_session_file_dir(sid)
    if not target_dir.exists() or not target_dir.is_dir():
        return {
            "session_id": sid,
            "run_id": sanitize_run_id(rid) if rid else "",
            "base_dir": str(target_dir),
            "count": 0,
            "files": [],
        }

    files: list[dict] = []
    session_dir = get_session_file_dir(sid)
    for path in target_dir.rglob("*"):
        if not path.exists() or not path.is_file():
            continue
        if rid:
            file_run_id = sanitize_run_id(rid)
            relative_path = Path(path).relative_to(target_dir).as_posix()
        else:
            relative_from_session = Path(path).relative_to(session_dir).as_posix()
            segments = [part for part in relative_from_session.split("/") if part]
            if len(segments) >= 2:
                file_run_id = segments[0]
                relative_path = "/".join(segments[1:])
            else:
                # backward compatibility for old files written directly under session root
                file_run_id = ""
                relative_path = relative_from_session
        files.append(
            {
                "session_id": sid,
                "run_id": file_run_id,
                "path": str(path),
                "relative_path": relative_path,
                "name": path.name,
                "size": int(path.stat().st_size),
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
                "download_url": build_session_file_download_url(sid, relative_path, run_id=file_run_id or None),
            }
        )

    files.sort(key=lambda item: str(item.get("relative_path") or ""))
    return {
        "session_id": sid,
        "run_id": sanitize_run_id(rid) if rid else "",
        "base_dir": str(target_dir),
        "count": len(files),
        "files": files,
    }


@router.get("/files/download-archive")
def download_session_archive(
    background_tasks: BackgroundTasks,
    session_id: str = Query(..., description="会话 ID"),
    run_id: str | None = Query(default=None, description="运行 ID（可选）"),
):
    """Download all generated files for one session/run as zip archive."""
    sid = sanitize_session_id(session_id)
    rid = str(run_id or "").strip()
    target_dir = get_session_run_file_dir(sid, rid) if rid else get_session_file_dir(sid)
    if not target_dir.exists() or not target_dir.is_dir():
        raise HTTPException(status_code=404, detail="会话目录不存在")

    file_rows: list[tuple[Path, str]] = []
    for path in target_dir.rglob("*"):
        if not path.exists() or not path.is_file():
            continue
        relative_path = Path(path).relative_to(target_dir).as_posix()
        file_rows.append((path, relative_path))
    if not file_rows:
        raise HTTPException(status_code=404, detail="暂无可下载文件")

    prefix = f"{sid}-{sanitize_run_id(rid)}-" if rid else f"{sid}-"
    tmp_file = tempfile.NamedTemporaryFile(prefix=prefix, suffix=".zip", delete=False)
    tmp_path = tmp_file.name
    tmp_file.close()

    with ZipFile(tmp_path, mode="w", compression=ZIP_DEFLATED) as zf:
        for path, relative_path in file_rows:
            zf.write(path, arcname=relative_path)

    background_tasks.add_task(_cleanup_temp_file, tmp_path)
    filename = f"{sid}-{sanitize_run_id(rid)}.zip" if rid else f"{sid}.zip"
    return FileResponse(
        path=tmp_path,
        filename=filename,
        media_type="application/zip",
    )
