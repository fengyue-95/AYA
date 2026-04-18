from __future__ import annotations

import pathlib
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.files import router as files_router


def _build_client() -> TestClient:
    app = FastAPI()
    app.include_router(files_router, prefix="/api")
    return TestClient(app)


def test_upload_chat_attachment_saves_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    client = _build_client()

    resp = client.post(
        "/api/files/upload",
        data={"session_id": "sess-1", "source": "picker"},
        files={"file": ("demo.txt", b"hello attachment", "text/plain")},
    )

    assert resp.status_code == 200
    data = resp.json()
    attachment = data["attachment"]
    assert attachment["session_id"] == "sess-1"
    assert attachment["kind"] == "document"
    saved_path = tmp_path / "sess-1" / attachment["relative_path"]
    assert saved_path.exists()
    assert saved_path.read_text(encoding="utf-8") == "hello attachment"


def test_upload_chat_attachment_rejects_unsupported_type(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    client = _build_client()

    resp = client.post(
        "/api/files/upload",
        data={"session_id": "sess-1", "source": "picker"},
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )

    assert resp.status_code == 400
    assert "不支持的附件类型" in resp.json()["detail"]
