from __future__ import annotations

import json

import tool.local.browser_hitl_tool as tool_mod


class FakeResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_browser_session_start_requires_task() -> None:
    assert "error" in tool_mod.browser_session_start("")


def test_browser_session_start_normalizes_absolute_html_path(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_http_json(method: str, path: str, payload=None):
        captured["method"] = method
        captured["path"] = path
        captured["payload"] = payload
        return {"ok": True, "session": {"session_id": "sid-a"}}

    monkeypatch.setattr(tool_mod, "_http_json", fake_http_json)
    monkeypatch.setattr(tool_mod, "_inject_novnc_url", lambda payload: payload)

    result = tool_mod.browser_session_start("Open the file /app/tetris.html in browser")
    assert result["ok"] is True
    payload = captured["payload"]
    assert isinstance(payload, dict)
    task = str(payload.get("task") or "")
    assert "file:///app/tetris.html" in task
    assert "http://127.0.0.1:5500/tetris.html" in task


def test_browser_session_start_normalizes_relative_html_path(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_http_json(method: str, path: str, payload=None):
        captured["method"] = method
        captured["path"] = path
        captured["payload"] = payload
        return {"ok": True, "session": {"session_id": "sid-b"}}

    monkeypatch.setattr(tool_mod, "_http_json", fake_http_json)
    monkeypatch.setattr(tool_mod, "_inject_novnc_url", lambda payload: payload)

    result = tool_mod.browser_session_start("open tetris.html in browser")
    assert result["ok"] is True
    payload = captured["payload"]
    assert isinstance(payload, dict)
    task = str(payload.get("task") or "")
    assert "file:///app/tetris.html" in task
    assert "http://127.0.0.1:5500/tetris.html" in task


def test_browser_session_control_rejects_invalid_action() -> None:
    result = tool_mod.browser_session_control("sid-1", "invalid")
    assert "error" in result


def test_browser_session_status_calls_api(monkeypatch) -> None:
    urls: list[str] = []

    def fake_urlopen(req, timeout=20):
        _ = timeout
        urls.append(req.full_url)
        if req.full_url.endswith("/sessions/sid-1"):
            return FakeResponse({"session_id": "sid-1", "status": "running"})
        if req.full_url.endswith("/config"):
            return FakeResponse({"novnc_url": "http://localhost:6080/vnc.html"})
        raise AssertionError(f"unexpected url: {req.full_url}")

    monkeypatch.setattr(tool_mod.urllib.request, "urlopen", fake_urlopen)

    result = tool_mod.browser_session_status("sid-1")
    assert result["session_id"] == "sid-1"
    assert result["status"] == "running"
    assert result["novnc_url"] == "http://localhost:6080/vnc.html"
    assert any(url.endswith("/sessions/sid-1") for url in urls)
    assert any(url.endswith("/config") for url in urls)


def test_browser_session_result_shape(monkeypatch) -> None:
    monkeypatch.setattr(
        tool_mod,
        "browser_session_status",
        lambda session_id: {
            "session_id": session_id,
            "status": "done",
            "result": "answer",
            "error": None,
            "human_mode": False,
            "updated_at": "2026-01-01T00:00:00Z",
        },
    )

    result = tool_mod.browser_session_result("sid-2")
    assert result == {
        "session_id": "sid-2",
        "status": "done",
        "result": "answer",
        "error": None,
        "human_mode": False,
        "updated_at": "2026-01-01T00:00:00Z",
    }
