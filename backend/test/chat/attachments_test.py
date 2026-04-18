from __future__ import annotations

from pathlib import Path
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.service.chat.attachments import (
    build_attachment_turn_context,
    classify_chat_attachment,
    normalize_chat_messages,
)


def test_classify_chat_attachment_accepts_supported_image() -> None:
    result = classify_chat_attachment("photo.png", "image/png")
    assert result["kind"] == "image"
    assert result["extraction_status"] == "supported"


def test_classify_chat_attachment_marks_pptx_as_unsupported_document() -> None:
    result = classify_chat_attachment("slides.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation")
    assert result["kind"] == "document"
    assert result["extraction_status"] == "unsupported"


def test_normalize_chat_messages_builds_attachment_summary_for_attachment_only_turn() -> None:
    messages = normalize_chat_messages(
        [
            {
                "role": "user",
                "content": "",
                "attachments": [
                    {
                        "attachment_id": "att-1",
                        "session_id": "sess-1",
                        "name": "photo.png",
                        "mime_type": "image/png",
                        "size": 128,
                        "kind": "image",
                        "relative_path": "uploads/att-1/photo.png",
                        "download_url": "/api/files/download?session_id=sess-1&path=uploads/att-1/photo.png",
                    }
                ],
            }
        ]
    )
    assert len(messages) == 1
    assert messages[0].raw_text == ""
    assert "用户上传了" in messages[0].content


def test_build_attachment_turn_context_extracts_text_document(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    target = tmp_path / "sess-1" / "uploads" / "att-1" / "notes.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("第一段\n第二段", encoding="utf-8")

    normalized = normalize_chat_messages(
        [
            {
                "role": "user",
                "content": "请总结",
                "attachments": [
                    {
                        "attachment_id": "att-1",
                        "session_id": "sess-1",
                        "name": "notes.txt",
                        "mime_type": "text/plain",
                        "size": target.stat().st_size,
                        "kind": "document",
                        "relative_path": "uploads/att-1/notes.txt",
                        "download_url": "/api/files/download?session_id=sess-1&path=uploads/att-1/notes.txt",
                        "extraction_status": "supported",
                    }
                ],
            }
        ]
    )
    ctx = build_attachment_turn_context(normalized[0], "sess-1")
    assert ctx.has_attachments is True
    assert ctx.has_images is False
    assert ctx.has_document_context is True
    assert "文档摘录" in ctx.prompt_block
    assert "第一段" in ctx.prompt_block


def test_build_attachment_turn_context_reports_unsupported_document(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SESSION_FILE_ROOT", str(tmp_path))
    target = tmp_path / "sess-1" / "uploads" / "att-1" / "slides.pptx"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"fake")

    normalized = normalize_chat_messages(
        [
            {
                "role": "user",
                "content": "",
                "attachments": [
                    {
                        "attachment_id": "att-1",
                        "session_id": "sess-1",
                        "name": "slides.pptx",
                        "mime_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                        "size": target.stat().st_size,
                        "kind": "document",
                        "relative_path": "uploads/att-1/slides.pptx",
                        "download_url": "/api/files/download?session_id=sess-1&path=uploads/att-1/slides.pptx",
                        "extraction_status": "unsupported",
                    }
                ],
            }
        ]
    )
    ctx = build_attachment_turn_context(normalized[0], "sess-1")
    assert ctx.has_attachments is True
    assert ctx.has_document_context is False
    assert "暂不支持解析" in ctx.unsupported_notice
