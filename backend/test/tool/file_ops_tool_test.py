from __future__ import annotations

import tempfile
from pathlib import Path

from backend.service.common.tool_runtime_events import bind_tool_event_context
from tool.local.file_ops import file_copy, file_list, file_mkdir, file_move, file_read, file_write


def test_file_copy_dir_to_existing_file_with_overwrite() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src_dir = root / "src_dir"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("A", encoding="utf-8")

        dst_file = root / "dst_target"
        dst_file.write_text("old", encoding="utf-8")

        result = file_copy(str(src_dir), str(dst_file), overwrite=True)
        assert result.get("status") == "ok"
        final_dst = Path(str(result["dst"]))
        assert final_dst.is_dir()
        assert (final_dst / "a.txt").read_text(encoding="utf-8") == "A"


def test_file_move_file_to_existing_dir_does_not_replace_dir() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        src_file = root / "src.txt"
        src_file.write_text("new", encoding="utf-8")

        dst_dir = root / "target"
        dst_dir.mkdir()
        (dst_dir / "keep.txt").write_text("keep", encoding="utf-8")
        (dst_dir / "src.txt").write_text("old", encoding="utf-8")

        result = file_move(str(src_file), str(dst_dir), overwrite=True)
        assert result.get("status") == "ok"
        assert dst_dir.exists() and dst_dir.is_dir()
        assert (dst_dir / "keep.txt").read_text(encoding="utf-8") == "keep"
        assert (dst_dir / "src.txt").read_text(encoding="utf-8") == "new"


def test_file_write_is_scoped_by_session_context(monkeypatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("SESSION_FILE_ROOT", tmpdir)
        generated_files: list[dict] = []

        with bind_tool_event_context(
            emitter=lambda _event_type, _payload: None,
            step_id="s1",
            round_index=1,
            session_id="sess-abc",
            run_id="run-xyz",
            generated_file_sink=lambda item: generated_files.append(dict(item)),
        ):
            result = file_write("demo/index.html", "<html>ok</html>")

        assert result.get("status") == "ok"
        assert result.get("session_scoped") is True
        assert result.get("session_id") == "sess-abc"
        assert result.get("run_id") == "run-xyz"
        assert result.get("active_run_id") == "run-xyz"
        assert result.get("relative_path") == "demo/index.html"
        final_path = Path(str(result.get("path", "")))
        assert final_path.exists()
        assert str(final_path).startswith(str((Path(tmpdir) / "sess-abc" / "run-xyz").resolve()))
        assert generated_files
        assert generated_files[0].get("run_id") == "run-xyz"
        assert generated_files[0].get("download_url", "").startswith("/api/files/download?")


def test_file_write_uses_scope_run_id_when_provided(monkeypatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("SESSION_FILE_ROOT", tmpdir)

        with bind_tool_event_context(
            emitter=lambda _event_type, _payload: None,
            step_id="s2",
            round_index=2,
            session_id="sess-abc",
            run_id="run-new",
            scope_run_id="run-root",
            generated_file_sink=lambda _item: None,
        ):
            write_result = file_write("demo/index.html", "<html>ok</html>")
            read_result = file_read("demo/index.html")

        assert write_result.get("status") == "ok"
        assert write_result.get("run_id") == "run-root"
        assert write_result.get("active_run_id") == "run-new"
        write_path = Path(str(write_result.get("path", "")))
        assert write_path.exists()
        assert str(write_path).startswith(str((Path(tmpdir) / "sess-abc" / "run-root").resolve()))
        assert read_result.get("status") == "ok"


def test_file_read_default_does_not_create_missing_file() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        target = root / "nested" / "a.txt"
        result = file_read(str(target))
        assert "文件不存在" in str(result.get("error") or "")
        assert not target.exists()


def test_file_read_can_auto_create_missing_file_when_enabled() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        target = root / "nested" / "a.txt"
        result = file_read(str(target), auto_create=True)
        assert result.get("status") == "ok"
        assert result.get("auto_created") is True
        assert target.exists()
        assert target.read_text(encoding="utf-8") == ""


def test_file_list_auto_creates_missing_dir() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        target = root / "missing_dir"
        result = file_list(str(target))
        assert result.get("status") == "ok"
        assert result.get("auto_created") is True
        assert target.exists() and target.is_dir()
        assert result.get("count") == 0


def test_file_mkdir_handles_none_parents_with_session_scope(monkeypatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("SESSION_FILE_ROOT", tmpdir)
        with bind_tool_event_context(
            emitter=lambda _event_type, _payload: None,
            step_id="s3",
            round_index=3,
            session_id="sess-abc",
            run_id="run-xyz",
            generated_file_sink=lambda _item: None,
        ):
            result = file_mkdir("autumn_ppt", parents=None)

        assert result.get("status") == "ok"
        created_path = Path(str(result.get("path", "")))
        assert created_path.exists() and created_path.is_dir()
