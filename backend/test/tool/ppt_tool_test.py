from __future__ import annotations

import base64
import importlib.util
import tempfile
from pathlib import Path

import pytest

from backend.service.common.tool_runtime_events import bind_tool_event_context
from tool.local import ppt_tool


def _write_tiny_png(path: Path) -> None:
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7Z8s8AAAAASUVORK5CYII="
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes)


def test_create_pptx_reports_missing_dependency(monkeypatch) -> None:
    monkeypatch.setattr(
        ppt_tool,
        "_load_pptx_deps",
        lambda: (None, None, "python-pptx 未安装，请先执行: pip install python-pptx"),
    )
    result = ppt_tool.create_pptx(output_path="demo", slides=[{"title": "首页"}])
    assert "error" in result
    assert "python-pptx" in str(result["error"])


def test_create_pptx_validates_slides() -> None:
    result = ppt_tool.create_pptx(output_path="demo", slides=[])
    assert "error" in result
    assert "slides 不能为空" in str(result["error"])


@pytest.mark.skipif(importlib.util.find_spec("pptx") is None, reason="python-pptx not installed")
def test_create_pptx_is_scoped_by_session_context(monkeypatch) -> None:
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
            result = ppt_tool.create_pptx(
                output_path="slides/demo",
                title="周报",
                subtitle="2026-W10",
                slides=[
                    {"title": "目标", "bullets": ["完成 A", "完成 B"]},
                    {"title": "风险", "content": "暂无高风险"},
                ],
            )

        assert result.get("status") == "ok"
        assert result.get("session_scoped") is True
        assert result.get("session_id") == "sess-abc"
        assert result.get("run_id") == "run-xyz"
        assert result.get("relative_path") == "slides/demo.pptx"
        path = Path(str(result.get("path", "")))
        assert path.exists()
        assert path.suffix == ".pptx"
        assert result.get("slide_count") == 3
        assert generated_files
        assert generated_files[0].get("download_url", "").startswith("/api/files/download?")


@pytest.mark.skipif(importlib.util.find_spec("pptx") is None, reason="python-pptx not installed")
def test_create_pptx_parses_structured_content_blocks() -> None:
    from pptx import Presentation

    with tempfile.TemporaryDirectory() as tmpdir:
        output_path = str(Path(tmpdir) / "spring_theme")
        result = ppt_tool.create_pptx(
            output_path=output_path,
            slides=[
                {
                    "title": "春天的定义与意义",
                    "content": [
                        {"type": "title", "text": "春天的定义与意义", "font_size": 36, "color": "#33691E"},
                        {"type": "text", "text": "春天是四季之首，象征着新生、希望和开始"},
                        {"type": "list", "items": ["天文定义：春分到夏至", "气候特征：气温回升，万物复苏"]},
                    ],
                }
            ],
        )

        assert result.get("status") == "ok"
        ppt_path = Path(str(result.get("path", "")))
        assert ppt_path.exists()

        presentation = Presentation(str(ppt_path))
        assert len(presentation.slides) == 1
        slide = presentation.slides[0]
        body_shape = next(
            (
                shape
                for shape in slide.shapes
                if getattr(shape, "has_text_frame", False) and shape != getattr(slide.shapes, "title", None)
            ),
            None,
        )
        assert body_shape is not None
        rendered_text = body_shape.text_frame.text
        assert "{'type'" not in rendered_text
        assert "[{" not in rendered_text
        assert "春天是四季之首，象征着新生、希望和开始" in rendered_text
        assert "天文定义：春分到夏至" in rendered_text
        assert "气候特征：气温回升，万物复苏" in rendered_text


def test_create_pptx_rejects_missing_image_path() -> None:
    result = ppt_tool.create_pptx(
        output_path="demo",
        slides=[{"title": "封面", "image_path": "missing/nope.png"}],
    )
    assert "error" in result
    assert "图片文件不存在" in str(result["error"])


def test_create_pptx_rejects_remote_image_url() -> None:
    result = ppt_tool.create_pptx(
        output_path="demo",
        slides=[{"title": "封面", "image_path": "https://example.com/a.jpg"}],
    )
    assert "error" in result
    assert "暂不支持 URL" in str(result["error"])


@pytest.mark.skipif(importlib.util.find_spec("pptx") is None, reason="python-pptx not installed")
def test_create_pptx_embeds_local_image() -> None:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        image_path = root / "images" / "leaf.png"
        _write_tiny_png(image_path)

        result = ppt_tool.create_pptx(
            output_path=str(root / "deck"),
            slides=[
                {
                    "title": "秋天配图",
                    "content": "这是带图片的页面",
                    "image_path": str(image_path),
                }
            ],
        )

        assert result.get("status") == "ok"
        ppt_path = Path(str(result.get("path", "")))
        assert ppt_path.exists()

        presentation = Presentation(str(ppt_path))
        assert len(presentation.slides) == 1
        slide = presentation.slides[0]
        pictures = [shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert len(pictures) >= 1
