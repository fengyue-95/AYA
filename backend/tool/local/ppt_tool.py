"""Local tool for generating PPTX files."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from backend.service.common.session_file_store import (
    build_session_file_download_url,
    resolve_session_scoped_path,
)
from backend.service.common.tool_loader import ToolSpec
from backend.service.common.tool_runtime_events import (
    emit_generated_file,
    get_bound_run_id,
    get_bound_scope_run_id,
    get_bound_session_id,
)


def _resolve_path_with_meta(raw_path: str) -> tuple[Path, dict[str, Any]]:
    text = str(raw_path or "").strip()
    session_id = get_bound_session_id()
    run_id = get_bound_scope_run_id() or get_bound_run_id()
    active_run_id = get_bound_run_id()
    if session_id:
        target, session_dir, relative_path = resolve_session_scoped_path(session_id, text, run_id=run_id or None)
        meta = {
            "session_scoped": True,
            "session_id": session_id,
            "run_id": run_id,
            "active_run_id": active_run_id,
            "session_dir": str(session_dir),
            "relative_path": relative_path,
            "download_url": build_session_file_download_url(session_id, relative_path, run_id=run_id or None),
        }
        return target, meta
    return Path(text).expanduser().resolve(), {}


def _load_pptx_deps() -> tuple[Any | None, Any | None, str | None]:
    try:
        from pptx import Presentation
    except ModuleNotFoundError:
        return None, None, "python-pptx 未安装，请先执行: pip install python-pptx"
    except Exception as exc:  # noqa: BLE001
        return None, None, f"加载 python-pptx 失败: {exc}"

    try:
        from pptx.util import Inches
    except Exception as exc:  # noqa: BLE001
        return None, None, f"加载 python-pptx util 失败: {exc}"

    return Presentation, Inches, None


def _normalize_output_path(output_path: str) -> str:
    text = str(output_path or "").strip()
    if not text:
        raise ValueError("output_path 不能为空")
    if not text.lower().endswith(".pptx"):
        text = f"{text}.pptx"
    return text


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _is_http_url(value: str) -> bool:
    text = str(value or "").strip().lower()
    return text.startswith("http://") or text.startswith("https://")


def _try_parse_structured_literal(raw_value: Any) -> Any | None:
    if isinstance(raw_value, (list, dict)):
        return raw_value
    if not isinstance(raw_value, str):
        return None
    text = raw_value.strip()
    if not text or text[0] not in "[{":
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, (list, dict)):
            return parsed
    except Exception:  # noqa: BLE001
        pass
    try:
        parsed = ast.literal_eval(text)
        if isinstance(parsed, (list, dict)):
            return parsed
    except Exception:  # noqa: BLE001
        pass
    return None


def _parse_block_payload(raw_payload: Any) -> tuple[str, list[str], str]:
    blocks: list[Any]
    if isinstance(raw_payload, list):
        blocks = raw_payload
    elif isinstance(raw_payload, dict):
        blocks = [raw_payload]
    else:
        return "", [], ""

    paragraphs: list[str] = []
    bullets: list[str] = []
    inferred_title = ""
    for raw_block in blocks:
        if not isinstance(raw_block, dict):
            text = _to_text(raw_block)
            if text:
                paragraphs.append(text)
            continue

        block_type = _to_text(raw_block.get("type")).lower()
        block_text = _to_text(raw_block.get("text"))
        if block_type == "title" and block_text and not inferred_title:
            inferred_title = block_text
            continue
        if block_text:
            paragraphs.append(block_text)

        items_raw = raw_block.get("items")
        if isinstance(items_raw, list):
            for item in items_raw:
                item_text = _to_text(item)
                if item_text:
                    bullets.append(item_text)
        elif items_raw is not None:
            item_text = _to_text(items_raw)
            if item_text:
                bullets.append(item_text)

    return "\n".join(paragraphs).strip(), bullets, inferred_title


def _extract_image_paths_from_blocks(raw_payload: Any) -> list[str]:
    blocks: list[Any]
    if isinstance(raw_payload, list):
        blocks = raw_payload
    elif isinstance(raw_payload, dict):
        blocks = [raw_payload]
    else:
        return []

    image_paths: list[str] = []
    for raw_block in blocks:
        if not isinstance(raw_block, dict):
            continue
        block_type = _to_text(raw_block.get("type")).lower()
        if block_type not in {"image", "img", "photo"}:
            continue
        path = _to_text(
            raw_block.get("path")
            or raw_block.get("image_path")
            or raw_block.get("src")
            or raw_block.get("url")
        )
        if path:
            image_paths.append(path)
    return image_paths


def _parse_optional_float(
    value: Any,
    *,
    slide_index: int,
    image_index: int,
    field: str,
    positive_only: bool,
) -> tuple[float | None, str | None]:
    text = _to_text(value)
    if not text:
        return None, None
    try:
        parsed = float(text)
    except Exception:  # noqa: BLE001
        return None, f"slides[{slide_index}].images[{image_index}].{field} 必须是数字"
    if positive_only and parsed <= 0:
        return None, f"slides[{slide_index}].images[{image_index}].{field} 必须大于 0"
    if not positive_only and parsed < 0:
        return None, f"slides[{slide_index}].images[{image_index}].{field} 不能小于 0"
    return parsed, None


def _normalize_slide_images(raw: dict[str, Any], *, slide_index: int, block_image_paths: list[str]) -> tuple[list[dict[str, Any]], str | None]:
    candidates: list[Any] = []
    image_path = _to_text(raw.get("image_path"))
    if image_path:
        candidates.append(image_path)
    for block_image_path in block_image_paths:
        if block_image_path:
            candidates.append(block_image_path)

    images_raw = raw.get("images")
    if images_raw is not None:
        if not isinstance(images_raw, list):
            return [], f"slides[{slide_index}].images 必须是数组"
        candidates.extend(images_raw)

    normalized: list[dict[str, Any]] = []
    for image_index, candidate in enumerate(candidates, start=1):
        if isinstance(candidate, str):
            item = {"path": candidate}
        elif isinstance(candidate, dict):
            item = candidate
        else:
            return [], f"slides[{slide_index}].images[{image_index}] 必须是字符串或对象"

        raw_path = _to_text(item.get("path") or item.get("image_path") or item.get("src") or item.get("url"))
        if not raw_path:
            return [], f"slides[{slide_index}].images[{image_index}].path 不能为空"
        if _is_http_url(raw_path):
            return [], f"slides[{slide_index}] 图片路径暂不支持 URL，请先使用 download_image 下载: {raw_path}"

        try:
            resolved_path, _ = _resolve_path_with_meta(raw_path)
        except Exception as exc:  # noqa: BLE001
            return [], f"slides[{slide_index}].images[{image_index}] 路径解析失败: {exc}"
        if not resolved_path.exists() or not resolved_path.is_file():
            return [], f"slides[{slide_index}] 图片文件不存在: {raw_path}"

        left, left_error = _parse_optional_float(
            item.get("left"),
            slide_index=slide_index,
            image_index=image_index,
            field="left",
            positive_only=False,
        )
        if left_error:
            return [], left_error
        top, top_error = _parse_optional_float(
            item.get("top"),
            slide_index=slide_index,
            image_index=image_index,
            field="top",
            positive_only=False,
        )
        if top_error:
            return [], top_error
        width, width_error = _parse_optional_float(
            item.get("width"),
            slide_index=slide_index,
            image_index=image_index,
            field="width",
            positive_only=True,
        )
        if width_error:
            return [], width_error
        height, height_error = _parse_optional_float(
            item.get("height"),
            slide_index=slide_index,
            image_index=image_index,
            field="height",
            positive_only=True,
        )
        if height_error:
            return [], height_error

        normalized.append(
            {
                "path": str(resolved_path),
                "left": left,
                "top": top,
                "width": width,
                "height": height,
            }
        )
    return normalized, None


def _default_image_box(index: int, total: int) -> tuple[float, float, float, float]:
    if total <= 1:
        return 6.0, 1.8, 3.2, 3.8
    if total == 2:
        if index == 0:
            return 5.6, 1.8, 3.5, 2.4
        return 5.6, 4.4, 3.5, 2.4
    col = index % 2
    row = index // 2
    return 5.2 + (col * 2.05), 1.8 + (row * 1.75), 1.9, 1.5


def _normalize_slides(raw_slides: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    if not isinstance(raw_slides, list) or not raw_slides:
        return [], "slides 不能为空"
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_slides, start=1):
        if not isinstance(raw, dict):
            return [], f"slides[{index}] 必须是对象"
        title = _to_text(raw.get("title"))

        content_raw = raw.get("content")
        content_blocks_raw = raw.get("content_blocks")
        content = ""
        parsed_content_blocks = _try_parse_structured_literal(content_blocks_raw)
        if parsed_content_blocks is None:
            parsed_content_blocks = _try_parse_structured_literal(content_raw)
        if parsed_content_blocks is not None:
            parsed_content, parsed_bullets, inferred_title = _parse_block_payload(parsed_content_blocks)
            if parsed_content:
                content = parsed_content
            if inferred_title and not title:
                title = inferred_title
            block_image_paths = _extract_image_paths_from_blocks(parsed_content_blocks)
        else:
            parsed_bullets = []
            content = _to_text(content_raw)
            block_image_paths = []

        if not title:
            return [], f"slides[{index}].title 不能为空"
        if content == title:
            content = ""

        notes = _to_text(raw.get("notes"))
        bullets_raw = raw.get("bullets")
        bullets: list[str] = []
        if bullets_raw is not None:
            if not isinstance(bullets_raw, list):
                return [], f"slides[{index}].bullets 必须是字符串数组"
            for bullet in bullets_raw:
                text = _to_text(bullet)
                if text:
                    bullets.append(text)
        for bullet in parsed_bullets:
            if bullet and bullet not in bullets:
                bullets.append(bullet)
        images, image_error = _normalize_slide_images(raw, slide_index=index, block_image_paths=block_image_paths)
        if image_error:
            return [], image_error
        normalized.append(
            {
                "title": title,
                "content": content,
                "bullets": bullets,
                "notes": notes,
                "images": images,
            }
        )
    return normalized, None


def _find_body_placeholder(slide: Any) -> Any | None:
    for shape in slide.placeholders:
        if not getattr(shape, "has_text_frame", False):
            continue
        if shape == getattr(slide.shapes, "title", None):
            continue
        return shape
    return None


def _apply_slide_text(slide: Any, *, title: str, content: str, bullets: list[str], notes: str, inches_ctor: Any) -> None:
    if slide.shapes.title is not None:
        slide.shapes.title.text = title

    body = _find_body_placeholder(slide)
    if body is None:
        left = inches_ctor(1.0)
        top = inches_ctor(1.8)
        width = inches_ctor(8.0)
        height = inches_ctor(4.8)
        body = slide.shapes.add_textbox(left, top, width, height)

    text_frame = body.text_frame
    text_frame.clear()

    wrote_anything = False
    if content:
        text_frame.text = content
        wrote_anything = True
    for bullet in bullets:
        paragraph = text_frame.add_paragraph() if wrote_anything else text_frame.paragraphs[0]
        paragraph.text = bullet
        paragraph.level = 0
        wrote_anything = True

    if notes:
        notes_frame = slide.notes_slide.notes_text_frame
        notes_frame.text = notes


def _apply_slide_images(slide: Any, *, images: list[dict[str, Any]], inches_ctor: Any) -> None:
    total = len(images)
    for index, image in enumerate(images):
        left = image.get("left")
        top = image.get("top")
        width = image.get("width")
        height = image.get("height")
        if left is None or top is None:
            default_left, default_top, default_width, default_height = _default_image_box(index, total)
            left = default_left if left is None else float(left)
            top = default_top if top is None else float(top)
            if width is None:
                width = default_width
            if height is None:
                height = default_height

        kwargs: dict[str, Any] = {}
        if width is not None:
            kwargs["width"] = inches_ctor(float(width))
        if height is not None:
            kwargs["height"] = inches_ctor(float(height))

        slide.shapes.add_picture(
            str(image.get("path") or ""),
            inches_ctor(float(left)),
            inches_ctor(float(top)),
            **kwargs,
        )


def create_pptx(
    output_path: str,
    slides: list[dict[str, Any]],
    title: str = "",
    subtitle: str = "",
    template_path: str = "",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a PPTX file from structured slide data."""
    try:
        normalized_output = _normalize_output_path(output_path)
    except ValueError as exc:
        return {"error": str(exc)}

    normalized_slides, slide_error = _normalize_slides(slides)
    if slide_error:
        return {"error": slide_error}

    Presentation, Inches, dep_error = _load_pptx_deps()
    if dep_error:
        return {"error": dep_error}

    try:
        target_path, path_meta = _resolve_path_with_meta(normalized_output)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"output_path 解析失败: {exc}"}
    if target_path.exists() and not overwrite:
        return {"error": f"目标文件已存在（如需覆盖请设置 overwrite=true）: {target_path}"}

    template = str(template_path or "").strip()
    template_abs: str | None = None
    try:
        if template:
            template_file, _ = _resolve_path_with_meta(template)
            if not template_file.exists() or not template_file.is_file():
                return {"error": f"模板文件不存在: {template}"}
            template_abs = str(template_file)
            presentation = Presentation(template_abs)
        else:
            presentation = Presentation()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"读取模板失败: {exc}"}

    try:
        if title:
            cover_layout = presentation.slide_layouts[0]
            cover = presentation.slides.add_slide(cover_layout)
            if cover.shapes.title is not None:
                cover.shapes.title.text = title
            if len(cover.placeholders) > 1:
                cover.placeholders[1].text = str(subtitle or "")

        body_layout_index = 1 if len(presentation.slide_layouts) > 1 else 0
        body_layout = presentation.slide_layouts[body_layout_index]
        for spec in normalized_slides:
            slide = presentation.slides.add_slide(body_layout)
            _apply_slide_text(
                slide,
                title=spec["title"],
                content=spec["content"],
                bullets=spec["bullets"],
                notes=spec["notes"],
                inches_ctor=Inches,
            )
            _apply_slide_images(
                slide,
                images=spec["images"],
                inches_ctor=Inches,
            )

        target_path.parent.mkdir(parents=True, exist_ok=True)
        presentation.save(str(target_path))
    except Exception as exc:  # noqa: BLE001
        return {"error": f"PPT 生成失败: {exc}"}

    result = {
        "status": "ok",
        "path": str(target_path),
        "slide_count": int(len(presentation.slides)),
        "content_slide_count": int(len(normalized_slides)),
        "size": target_path.stat().st_size if target_path.exists() else 0,
        "template_path": template_abs or "",
    }
    if path_meta:
        result.update(path_meta)
        emit_generated_file(
            {
                "session_id": str(path_meta.get("session_id") or ""),
                "run_id": str(path_meta.get("run_id") or ""),
                "path": str(target_path),
                "relative_path": str(path_meta.get("relative_path") or ""),
                "name": target_path.name,
                "size": target_path.stat().st_size if target_path.exists() else 0,
                "download_url": str(path_meta.get("download_url") or ""),
            }
        )
    return result


TOOL_SPECS = [
    ToolSpec(
        name="create_pptx",
        description="Create a PPTX deck from structured slides data.",
        input_schema={
            "type": "object",
            "properties": {
                "output_path": {
                    "type": "string",
                    "description": "输出 PPT 文件路径（.pptx，未带后缀会自动补全）",
                },
                "slides": {
                    "type": "array",
                    "description": "幻灯片内容列表，至少 1 页",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "页面标题"},
                            "content": {
                                "description": "正文，可传字符串或结构化块（数组/对象）",
                                "anyOf": [
                                    {"type": "string"},
                                    {"type": "array"},
                                    {"type": "object"},
                                ],
                            },
                            "content_blocks": {
                                "description": "可选的结构化块内容（优先于 content 文本）",
                                "anyOf": [
                                    {"type": "array"},
                                    {"type": "object"},
                                ],
                            },
                            "bullets": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "要点列表（可选）",
                            },
                            "image_path": {"type": "string", "description": "单张图片路径（可选）"},
                            "images": {
                                "type": "array",
                                "description": "多图配置（可选）",
                                "items": {
                                    "anyOf": [
                                        {"type": "string"},
                                        {
                                            "type": "object",
                                            "properties": {
                                                "path": {"type": "string"},
                                                "image_path": {"type": "string"},
                                                "src": {"type": "string"},
                                                "url": {"type": "string"},
                                                "left": {"type": "number", "description": "距左英寸"},
                                                "top": {"type": "number", "description": "距上英寸"},
                                                "width": {"type": "number", "description": "宽度英寸"},
                                                "height": {"type": "number", "description": "高度英寸"},
                                            },
                                            "additionalProperties": False,
                                        },
                                    ]
                                },
                            },
                            "notes": {"type": "string", "description": "讲者备注（可选）"},
                        },
                        "required": ["title"],
                        "additionalProperties": False,
                    },
                },
                "title": {"type": "string", "description": "封面标题（可选）"},
                "subtitle": {"type": "string", "description": "封面副标题（可选）"},
                "template_path": {"type": "string", "description": "模板 PPTX 路径（可选）"},
                "overwrite": {"type": "boolean", "description": "是否覆盖已存在文件，默认 false"},
            },
            "required": ["output_path", "slides"],
            "additionalProperties": False,
        },
        handler=create_pptx,
    )
]
