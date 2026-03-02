"""Local tools for browser HITL session control."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

from service.common.tool_loader import ToolSpec


def _base_url() -> str:
    return os.getenv("BROWSER_HITL_API_BASE", "http://127.0.0.1:8000/api/browser-hitl").rstrip("/")


_SCHEME_PATTERN = re.compile(r"\b(?:https?|file)://", re.IGNORECASE)
_ABS_HTML_PATH_PATTERN = re.compile(r"(/[\w./-]+\.html?)", re.IGNORECASE)
_REL_HTML_PATH_PATTERN = re.compile(r"\b([\w./-]+\.html?)\b", re.IGNORECASE)


def _normalize_browser_task(task: str) -> str:
    """Normalize local-html tasks to avoid being misread as https://<file>.html."""
    text = str(task or "").strip()
    if not text:
        return text
    if _SCHEME_PATTERN.search(text):
        return text

    match = _ABS_HTML_PATH_PATTERN.search(text)
    file_name = ""
    file_path = ""
    if match:
        file_path = match.group(1)
        file_name = file_path.rsplit("/", 1)[-1]
    else:
        rel = _REL_HTML_PATH_PATTERN.search(text)
        if rel:
            rel_path = rel.group(1).lstrip("./")
            file_name = rel_path.rsplit("/", 1)[-1]
            file_path = f"/app/{rel_path}"
    if not file_path or not file_name:
        return text

    return (
        f"Open file://{file_path} in browser. "
        f"If direct file open fails, run `python3 -m http.server 5500` in /app, "
        f"then open http://127.0.0.1:5500/{file_name} and verify page content."
    )


def _http_json(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{_base_url()}{path}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, method=method.upper(), data=data)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            text = resp.read().decode("utf-8")
            if not text.strip():
                return {}
            decoded = json.loads(text)
            return decoded if isinstance(decoded, dict) else {"data": decoded}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8")
        return {
            "error": f"HTTP {exc.code}",
            "detail": detail,
            "path": path,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "error": str(exc),
            "path": path,
        }


def _inject_novnc_url(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return payload
    if str(payload.get("novnc_url") or "").strip():
        return payload
    cfg = _http_json("GET", "/config")
    novnc = str(cfg.get("novnc_url") or "").strip()
    if not novnc:
        return payload
    enriched = dict(payload)
    enriched["novnc_url"] = novnc
    return enriched


def browser_session_start(task: str) -> dict[str, Any]:
    """Start a browser HITL session."""
    normalized_task = _normalize_browser_task(task)
    if not str(normalized_task or "").strip():
        return {"error": "task is required"}
    data = _http_json("POST", "/sessions", {"task": normalized_task})
    return _inject_novnc_url(data)


def browser_session_status(session_id: str) -> dict[str, Any]:
    """Get browser HITL session status."""
    sid = str(session_id or "").strip()
    if not sid:
        return {"error": "session_id is required"}
    data = _http_json("GET", f"/sessions/{sid}")
    return _inject_novnc_url(data)


def browser_session_control(session_id: str, action: str) -> dict[str, Any]:
    """Control browser HITL session state."""
    sid = str(session_id or "").strip()
    act = str(action or "").strip().lower()
    if not sid:
        return {"error": "session_id is required"}

    mapping = {
        "pause_for_human": f"/sessions/{sid}/pause_for_human",
        "resume": f"/sessions/{sid}/resume",
        "stop": f"/sessions/{sid}/stop",
    }
    target = mapping.get(act)
    if not target:
        return {
            "error": "action must be one of pause_for_human/resume/stop",
            "action": action,
        }
    data = _http_json("POST", target, {})
    return _inject_novnc_url(data)


def browser_session_result(session_id: str) -> dict[str, Any]:
    """Fetch final state/result for browser HITL session."""
    snapshot = browser_session_status(session_id)
    if snapshot.get("error"):
        return snapshot
    return {
        "session_id": snapshot.get("session_id"),
        "status": snapshot.get("status"),
        "result": snapshot.get("result"),
        "error": snapshot.get("error"),
        "human_mode": snapshot.get("human_mode"),
        "updated_at": snapshot.get("updated_at"),
    }


TOOL_SPECS = [
    ToolSpec(
        name="browser_session_start",
        description="Start a browser HITL session and return session metadata.",
        input_schema={
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Natural language browser task",
                }
            },
            "required": ["task"],
            "additionalProperties": False,
        },
        handler=browser_session_start,
    ),
    ToolSpec(
        name="browser_session_status",
        description="Get browser HITL session status.",
        input_schema={
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Browser HITL session id",
                }
            },
            "required": ["session_id"],
            "additionalProperties": False,
        },
        handler=browser_session_status,
    ),
    ToolSpec(
        name="browser_session_control",
        description="Control browser HITL session (pause_for_human/resume/stop).",
        input_schema={
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Browser HITL session id",
                },
                "action": {
                    "type": "string",
                    "enum": ["pause_for_human", "resume", "stop"],
                },
            },
            "required": ["session_id", "action"],
            "additionalProperties": False,
        },
        handler=browser_session_control,
    ),
    ToolSpec(
        name="browser_session_result",
        description="Fetch final result/error for browser HITL session.",
        input_schema={
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Browser HITL session id",
                }
            },
            "required": ["session_id"],
            "additionalProperties": False,
        },
        handler=browser_session_result,
    ),
]
