"""Chat attachment normalization and extraction helpers."""
from __future__ import annotations

import json
import mimetypes
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from backend.service.common.session_file_store import (
    build_session_file_download_url,
    normalize_relative_file_path,
    resolve_session_scoped_path,
    sanitize_run_id,
    sanitize_session_id,
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".csv"}
EXTRACTABLE_DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {".pdf", ".docx"}
ALLOWED_UNSUPPORTED_DOCUMENT_EXTENSIONS = {".doc", ".xls", ".xlsx", ".ppt", ".pptx"}
ALLOWED_DOCUMENT_EXTENSIONS = EXTRACTABLE_DOCUMENT_EXTENSIONS | ALLOWED_UNSUPPORTED_DOCUMENT_EXTENSIONS
DOCUMENT_MIME_MAP = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".json": "application/json",
    ".yaml": "application/x-yaml",
    ".yml": "application/x-yaml",
    ".csv": "text/csv",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def _message_get(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, dict):
        return message.get(key, default)
    return getattr(message, key, default)


@dataclass
class NormalizedChatMessage:
    """Normalized chat message for internal processing."""

    role: str
    content: str
    raw_text: str
    parts: list[dict[str, Any]]
    attachments: list[dict[str, Any]]


@dataclass
class AttachmentTurnContext:
    """Resolved attachments for the latest user turn."""

    attachments: list[dict[str, Any]]
    parts: list[dict[str, Any]]
    image_paths: list[str]
    prompt_block: str
    unsupported_notice: str
    has_attachments: bool
    has_images: bool
    has_document_context: bool


def _env_int(name: str, default: int) -> int:
    raw = str(os.getenv(name, "") or "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except Exception:
        return default


def sanitize_upload_filename(raw_name: str | None) -> str:
    """Normalize an uploaded file name."""
    base = Path(str(raw_name or "").strip() or "attachment").name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not safe:
        safe = "attachment"
    stem, ext = os.path.splitext(safe)
    stem = (stem or "attachment")[:80]
    ext = ext[:20]
    return f"{stem}{ext}"


def classify_chat_attachment(name: str | None, mime_type: str | None = None) -> dict[str, str]:
    """Classify one uploaded file as image/document and parsing support."""
    safe_name = sanitize_upload_filename(name)
    ext = Path(safe_name).suffix.lower()
    guessed_mime, _ = mimetypes.guess_type(safe_name)
    normalized_mime = str(mime_type or "").strip().lower() or (guessed_mime or "")

    if ext in IMAGE_EXTENSIONS or normalized_mime.startswith("image/"):
        return {
            "kind": "image",
            "mime_type": normalized_mime or guessed_mime or "application/octet-stream",
            "extraction_status": "supported",
            "name": safe_name,
        }

    if ext in ALLOWED_DOCUMENT_EXTENSIONS:
        extraction_status = "supported" if ext in EXTRACTABLE_DOCUMENT_EXTENSIONS else "unsupported"
        return {
            "kind": "document",
            "mime_type": normalized_mime or DOCUMENT_MIME_MAP.get(ext, guessed_mime or "application/octet-stream"),
            "extraction_status": extraction_status,
            "name": safe_name,
        }

    if normalized_mime in {"text/plain", "text/markdown", "text/csv", "application/json", "application/pdf"}:
        ext = {
            "text/plain": ".txt",
            "text/markdown": ".md",
            "text/csv": ".csv",
            "application/json": ".json",
            "application/pdf": ".pdf",
        }[normalized_mime]
        extraction_status = "supported"
        return {
            "kind": "document",
            "mime_type": normalized_mime,
            "extraction_status": extraction_status,
            "name": safe_name if Path(safe_name).suffix else f"{safe_name}{ext}",
        }

    raise ValueError(f"不支持的附件类型: {safe_name}")


def build_chat_attachment_relative_path(attachment_id: str, file_name: str | None) -> str:
    """Build a safe relative path for one uploaded chat attachment."""
    safe_attachment_id = sanitize_run_id(attachment_id)
    safe_name = sanitize_upload_filename(file_name)
    return f"uploads/{safe_attachment_id}/{safe_name}"


def build_chat_attachment_metadata(
    *,
    session_id: str,
    attachment_id: str,
    file_name: str,
    mime_type: str,
    size: int,
    kind: str,
    relative_path: str,
    extraction_status: str,
    source: str | None = None,
) -> dict[str, Any]:
    """Build normalized attachment metadata returned to clients."""
    sid = sanitize_session_id(session_id)
    rel = normalize_relative_file_path(relative_path).as_posix()
    return {
        "attachment_id": str(attachment_id or "").strip(),
        "session_id": sid,
        "name": sanitize_upload_filename(file_name),
        "mime_type": str(mime_type or "").strip(),
        "size": max(0, int(size or 0)),
        "kind": str(kind or "").strip(),
        "relative_path": rel,
        "download_url": build_session_file_download_url(sid, rel),
        "source": str(source or "").strip() or None,
        "extraction_status": str(extraction_status or "").strip() or None,
    }


def _normalize_attachment_item(item: Any) -> dict[str, Any] | None:
    if hasattr(item, "model_dump"):
        try:
            item = item.model_dump(exclude_none=True)
        except Exception:
            return None
    if not isinstance(item, dict):
        return None
    attachment_id = str(item.get("attachment_id") or "").strip()
    relative_path = str(item.get("relative_path") or "").strip()
    name = sanitize_upload_filename(item.get("name"))
    if not relative_path or not name:
        return None
    kind = str(item.get("kind") or "").strip().lower()
    extraction_status = str(item.get("extraction_status") or "").strip().lower() or None
    if not kind:
        try:
            classified = classify_chat_attachment(name, item.get("mime_type"))
            kind = classified["kind"]
            extraction_status = classified["extraction_status"]
        except Exception:
            kind = "document"
    return {
        "attachment_id": attachment_id,
        "session_id": str(item.get("session_id") or "").strip(),
        "name": name,
        "mime_type": str(item.get("mime_type") or "").strip(),
        "size": max(0, int(item.get("size") or 0)),
        "kind": kind,
        "relative_path": relative_path,
        "download_url": str(item.get("download_url") or "").strip(),
        "source": str(item.get("source") or "").strip() or None,
        "extraction_status": extraction_status,
    }


def _normalize_part_item(item: Any) -> dict[str, Any] | None:
    if hasattr(item, "model_dump"):
        try:
            item = item.model_dump(exclude_none=True)
        except Exception:
            return None
    if not isinstance(item, dict):
        return None
    part_type = str(item.get("type") or "").strip().lower()
    if not part_type:
        return None
    normalized: dict[str, Any] = {"type": part_type}
    text = str(item.get("text") or "")
    attachment_id = str(item.get("attachment_id") or "").strip()
    if text:
        normalized["text"] = text
    if attachment_id:
        normalized["attachment_id"] = attachment_id
    for key in ("name", "mime_type", "kind"):
        value = str(item.get(key) or "").strip()
        if value:
            normalized[key] = value
    return normalized


def get_message_raw_text(message: Any) -> str:
    """Extract raw text from message content or structured parts."""
    parts = _message_get(message, "parts", None)
    if isinstance(parts, list) and parts:
        chunks: list[str] = []
        for item in parts:
            normalized = _normalize_part_item(item)
            if normalized and normalized.get("type") == "text":
                text = str(normalized.get("text") or "")
                if text:
                    chunks.append(text)
        if chunks:
            return "\n".join(chunks).strip()
    return str(_message_get(message, "content", "") or "").strip()


def get_message_attachments(message: Any) -> list[dict[str, Any]]:
    """Extract normalized attachment list from one message."""
    raw = _message_get(message, "attachments", None)
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        normalized = _normalize_attachment_item(item)
        if not normalized:
            continue
        key = (
            f"{normalized['attachment_id']}|{normalized['relative_path']}|"
            f"{normalized['kind']}|{normalized['name']}"
        )
        if key in seen:
            continue
        seen.add(key)
        rows.append(normalized)
    return rows


def build_message_parts(message: Any) -> list[dict[str, Any]]:
    """Build normalized parts for persistence and replay."""
    raw_parts = _message_get(message, "parts", None)
    attachments = get_message_attachments(message)
    rows: list[dict[str, Any]] = []
    seen_attachment_ids: set[str] = set()

    if isinstance(raw_parts, list):
        for item in raw_parts:
            normalized = _normalize_part_item(item)
            if not normalized:
                continue
            attachment_id = str(normalized.get("attachment_id") or "").strip()
            if attachment_id:
                seen_attachment_ids.add(attachment_id)
            rows.append(normalized)

    raw_text = get_message_raw_text(message)
    if raw_text and not any(item.get("type") == "text" for item in rows):
        rows.insert(0, {"type": "text", "text": raw_text})

    for attachment in attachments:
        attachment_id = str(attachment.get("attachment_id") or "").strip()
        if attachment_id and attachment_id in seen_attachment_ids:
            continue
        rows.append(
            {
                "type": f"{attachment.get('kind')}_attachment",
                "attachment_id": attachment_id or None,
                "name": attachment.get("name") or "",
                "mime_type": attachment.get("mime_type") or "",
                "kind": attachment.get("kind") or "",
            }
        )
        if attachment_id:
            seen_attachment_ids.add(attachment_id)
    return rows


def summarize_message_attachments(attachments: list[dict[str, Any]]) -> str:
    """Build a human-readable attachment summary."""
    if not attachments:
        return ""
    image_count = sum(1 for item in attachments if item.get("kind") == "image")
    document_count = sum(1 for item in attachments if item.get("kind") == "document")
    names = [str(item.get("name") or "").strip() for item in attachments if str(item.get("name") or "").strip()]
    lines: list[str] = []
    if image_count:
        lines.append(f"{image_count} 张图片")
    if document_count:
        lines.append(f"{document_count} 个文档")
    head = "用户上传了" + "、".join(lines) if lines else "用户上传了附件"
    if names:
        return f"{head}：{'；'.join(names[:3])}"
    return head


def normalize_chat_messages(messages: Sequence[Any]) -> list[NormalizedChatMessage]:
    """Normalize incoming HTTP/WS messages for internal processing."""
    normalized: list[NormalizedChatMessage] = []
    for message in list(messages or []):
        role = str(_message_get(message, "role", "") or "").strip().lower()
        raw_text = get_message_raw_text(message)
        attachments = get_message_attachments(message)
        parts = build_message_parts(message)
        content = raw_text or summarize_message_attachments(attachments)
        normalized.append(
            NormalizedChatMessage(
                role=role,
                content=content,
                raw_text=raw_text,
                parts=parts,
                attachments=attachments,
            )
        )
    return normalized


def get_latest_user_message(messages: Sequence[NormalizedChatMessage]) -> NormalizedChatMessage | None:
    """Return the latest normalized user message."""
    if not messages:
        return None
    return next((item for item in reversed(messages) if item.role == "user"), messages[-1])


def _read_text_like_document(path: Path, suffix: str) -> str:
    if suffix in {".json"}:
        text = path.read_text(encoding="utf-8", errors="ignore")
        try:
            parsed = json.loads(text)
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except Exception:
            return text
    return path.read_text(encoding="utf-8", errors="ignore")


def _read_pdf_document(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - dependency-driven
        raise RuntimeError("缺少 pypdf，无法解析 PDF") from exc
    reader = PdfReader(str(path))
    parts: list[str] = []
    max_pages = _env_int("CHAT_ATTACHMENT_PDF_MAX_PAGES", 20)
    for page in reader.pages[:max_pages]:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            parts.append(text)
    return "\n".join(parts)


def _read_docx_document(path: Path) -> str:
    try:
        from docx import Document
    except Exception as exc:  # pragma: no cover - dependency-driven
        raise RuntimeError("缺少 python-docx，无法解析 DOCX") from exc
    document = Document(str(path))
    lines = [str(paragraph.text or "").strip() for paragraph in document.paragraphs]
    return "\n".join(line for line in lines if line)


def _normalize_extracted_text(raw: str, max_chars: int) -> str:
    text = str(raw or "").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = text.strip()
    if max_chars > 0 and len(text) > max_chars:
        text = f"{text[:max_chars].rstrip()}\n...[truncated]"
    return text


def extract_document_text(attachment: dict[str, Any], session_id: str, max_chars: int) -> str:
    """Extract bounded text from one supported document attachment."""
    target, _, _ = resolve_session_scoped_path(session_id, attachment.get("relative_path"))
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在: {attachment.get('name') or attachment.get('relative_path')}")
    suffix = target.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        raw = _read_text_like_document(target, suffix)
    elif suffix == ".pdf":
        raw = _read_pdf_document(target)
    elif suffix == ".docx":
        raw = _read_docx_document(target)
    else:
        raise ValueError(f"当前暂不支持解析 {suffix or '该文件类型'}")
    return _normalize_extracted_text(raw, max_chars=max_chars)


def _format_attachment_notice(
    unsupported: list[dict[str, Any]],
    failed: list[tuple[dict[str, Any], str]],
) -> str:
    lines: list[str] = []
    if unsupported:
        names = "；".join(str(item.get("name") or item.get("relative_path") or "未命名文件") for item in unsupported)
        lines.append(f"已收到以下文件，但当前暂不支持解析其内容：{names}。")
    if failed:
        details = "；".join(
            f"{item.get('name') or item.get('relative_path') or '未命名文件'}（{reason}）"
            for item, reason in failed
        )
        lines.append(f"以下附件解析失败：{details}。")
    return "\n".join(lines).strip()


def build_attachment_turn_context(
    message: NormalizedChatMessage | None,
    session_id: str,
) -> AttachmentTurnContext:
    """Resolve latest-turn attachments into prompt block and image paths."""
    if message is None or not message.attachments:
        return AttachmentTurnContext(
            attachments=[],
            parts=[],
            image_paths=[],
            prompt_block="",
            unsupported_notice="",
            has_attachments=False,
            has_images=False,
            has_document_context=False,
        )

    max_count = _env_int("CHAT_ATTACHMENT_MAX_COUNT", 6)
    if len(message.attachments) > max_count:
        raise ValueError(f"单条消息最多支持 {max_count} 个附件")

    prompt_lines: list[str] = []
    image_paths: list[str] = []
    image_names: list[str] = []
    document_names: list[str] = []
    document_blocks: list[str] = []
    unsupported: list[dict[str, Any]] = []
    failed: list[tuple[dict[str, Any], str]] = []
    per_doc_chars = _env_int("CHAT_ATTACHMENT_DOC_MAX_CHARS_PER_FILE", 4000)
    total_doc_chars = _env_int("CHAT_ATTACHMENT_DOC_MAX_CHARS_TOTAL", 12000)
    remaining_chars = total_doc_chars

    for attachment in message.attachments:
        try:
            target, _, _ = resolve_session_scoped_path(session_id, attachment.get("relative_path"))
        except Exception as exc:
            failed.append((attachment, str(exc)))
            continue
        if not target.exists() or not target.is_file():
            failed.append((attachment, "文件不存在"))
            continue
        if attachment.get("kind") == "image":
            image_paths.append(str(target))
            image_names.append(str(attachment.get("name") or target.name))
            continue

        document_names.append(str(attachment.get("name") or target.name))
        if str(attachment.get("extraction_status") or "").strip().lower() != "supported":
            unsupported.append(attachment)
            continue
        if remaining_chars <= 0:
            continue
        try:
            excerpt = extract_document_text(
                attachment,
                session_id=session_id,
                max_chars=min(per_doc_chars, remaining_chars),
            )
        except Exception as exc:
            failed.append((attachment, str(exc)))
            continue
        if not excerpt:
            failed.append((attachment, "未提取到文本内容"))
            continue
        document_blocks.append(
            f"[文档] {attachment.get('name') or target.name}\n{excerpt}"
        )
        remaining_chars = max(0, remaining_chars - len(excerpt))

    if image_names or document_names:
        prompt_lines.append("### 用户上传的附件")
        if image_names:
            prompt_lines.append(f"- 图片：{'；'.join(image_names)}")
        if document_names:
            prompt_lines.append(f"- 文档：{'；'.join(document_names)}")
    if document_blocks:
        prompt_lines.append("### 文档摘录")
        prompt_lines.append("\n\n".join(document_blocks))

    if not message.raw_text.strip():
        if image_paths and document_blocks:
            prompt_lines.append("### 附件任务\n用户未提供额外文字，请结合图片与文档概述核心内容，并给出关键结论。")
        elif image_paths:
            prompt_lines.append("### 附件任务\n用户未提供额外文字，请先描述上传图片的关键信息，再给出简洁总结。")
        elif document_blocks:
            prompt_lines.append("### 附件任务\n用户未提供额外文字，请先概述上传文档的核心内容，再给出重点摘要。")

    return AttachmentTurnContext(
        attachments=[dict(item) for item in message.attachments],
        parts=[dict(item) for item in message.parts],
        image_paths=image_paths,
        prompt_block="\n\n".join(line for line in prompt_lines if str(line).strip()).strip(),
        unsupported_notice=_format_attachment_notice(unsupported, failed),
        has_attachments=True,
        has_images=bool(image_paths),
        has_document_context=bool(document_blocks),
    )
