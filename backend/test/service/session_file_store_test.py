from __future__ import annotations

from pathlib import Path
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.common.session_file_store import (
    build_chat_attachment_relative_path,
    resolve_session_scoped_path,
    sanitize_session_id,
)


def test_sanitize_session_id_keeps_safe_chars() -> None:
    assert sanitize_session_id("abc-123_X") == "abc-123_X"
    assert sanitize_session_id("a/b?c") == "a_b_c"
    assert sanitize_session_id("") == "unknown"


def test_resolve_session_scoped_path_normalizes_absolute_like_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    target, session_dir, rel = resolve_session_scoped_path("sess-1", "/app/tetris.html")
    assert session_dir == (tmp_path / "sess-1").resolve()
    assert target == (tmp_path / "sess-1" / "app" / "tetris.html").resolve()
    assert rel == "app/tetris.html"


def test_resolve_session_scoped_path_under_run_directory(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    target, session_dir, rel = resolve_session_scoped_path("sess-1", "demo/index.html", run_id="run-1")
    assert session_dir == (tmp_path / "sess-1" / "run-1").resolve()
    assert target == (tmp_path / "sess-1" / "run-1" / "demo" / "index.html").resolve()
    assert rel == "demo/index.html"


def test_resolve_session_scoped_path_rejects_empty_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    with pytest.raises(ValueError):
        resolve_session_scoped_path("sess-1", "")


def test_build_chat_attachment_relative_path_uses_upload_prefix() -> None:
    relative = build_chat_attachment_relative_path("att-1", "../demo?.png")
    assert relative.startswith("uploads/att-1/")
    assert relative.endswith("demo_.png")
