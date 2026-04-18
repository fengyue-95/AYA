from __future__ import annotations

import tempfile
from pathlib import Path

from backend.service.common.tool_runtime_events import bind_tool_event_context
from tool.local import image_tool


class _FakeResponse:
    def __init__(self, payload: bytes, content_type: str) -> None:
        self._payload = payload
        self.headers = {"Content-Type": content_type}

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def test_search_images_requires_provider_api_key(monkeypatch) -> None:
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    result = image_tool.search_images(query="autumn", provider="pexels")
    assert "error" in result
    assert "PEXELS_API_KEY" in str(result["error"])


def test_search_images_maps_pexels_payload(monkeypatch) -> None:
    monkeypatch.setenv("PEXELS_API_KEY", "pexels-test-key")
    monkeypatch.setattr(
        image_tool,
        "_http_get_json",
        lambda *_args, **_kwargs: {
            "total_results": 1,
            "photos": [
                {
                    "id": 101,
                    "alt": "Autumn forest",
                    "width": 1920,
                    "height": 1080,
                    "photographer": "Alice",
                    "photographer_url": "https://www.pexels.com/@alice",
                    "url": "https://www.pexels.com/photo/autumn-forest-101/",
                    "src": {
                        "large2x": "https://images.pexels.com/photos/101/large2x.jpg",
                        "medium": "https://images.pexels.com/photos/101/medium.jpg",
                    },
                }
            ],
        },
    )
    result = image_tool.search_images(query="autumn", provider="pexels", per_page=5, page=1)
    assert result.get("status") == "ok"
    assert result.get("provider") == "pexels"
    assert result.get("count") == 1
    first = result.get("items", [])[0]
    assert first.get("image_url") == "https://images.pexels.com/photos/101/large2x.jpg"
    assert first.get("author_name") == "Alice"
    assert first.get("source_url") == "https://www.pexels.com/photo/autumn-forest-101/"


def test_download_image_is_scoped_by_session_context(monkeypatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("SESSION_FILE_ROOT", tmpdir)
        monkeypatch.setattr(
            image_tool.urllib.request,
            "urlopen",
            lambda _req, timeout=0: _FakeResponse(b"fake-jpeg-data", "image/jpeg"),
        )
        generated_files: list[dict] = []
        with bind_tool_event_context(
            emitter=lambda _event_type, _payload: None,
            step_id="s1",
            round_index=1,
            session_id="sess-img",
            run_id="run-img",
            generated_file_sink=lambda item: generated_files.append(dict(item)),
        ):
            result = image_tool.download_image(
                url="https://images.example.com/autumn.jpg",
                output_path="images/autumn.jpg",
            )

        assert result.get("status") == "ok"
        assert result.get("session_scoped") is True
        assert result.get("relative_path") == "images/autumn.jpg"
        file_path = Path(str(result.get("path", "")))
        assert file_path.exists()
        assert file_path.read_bytes() == b"fake-jpeg-data"
        assert generated_files
        assert generated_files[0].get("download_url", "").startswith("/api/files/download?")


def test_download_image_rejects_non_image_payload(monkeypatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        target = Path(tmpdir) / "not_image.jpg"
        monkeypatch.setattr(
            image_tool.urllib.request,
            "urlopen",
            lambda _req, timeout=0: _FakeResponse(b"<html>forbidden</html>", "text/html; charset=utf-8"),
        )
        result = image_tool.download_image(
            url="https://example.com/page",
            output_path=str(target),
        )
        assert "error" in result
        assert "不是图片" in str(result.get("error"))
        assert not target.exists()
