"""Local tools for browser HITL session control."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from backend.service.common.session_file_store import resolve_session_scoped_path
from backend.service.common.tool_runtime_events import (
    get_bound_run_id,
    get_bound_scope_run_id,
    get_bound_session_id,
)
from backend.service.common.tool_loader import ToolSpec


def _base_url() -> str:
    return os.getenv("BROWSER_HITL_API_BASE", "http://127.0.0.1:8000/api/browser-hitl").rstrip("/")


_ABS_HTML_PATH_PATTERN = re.compile(r"(/[\w./-]+\.html?)", re.IGNORECASE)
_REL_HTML_PATH_PATTERN = re.compile(r"\b([\w./-]+\.html?)\b", re.IGNORECASE)
_LOCAL_URL_HTML_PATTERN = re.compile(
    r"https?://(?:127\.0\.0\.1|localhost):\d+/([\w./-]+\.html?)",
    re.IGNORECASE,
)


def _resolve_local_html_path(task: str) -> str:
    """Resolve local html path to current run folder when possible."""
    text = str(task or "").strip()
    if not text:
        return ""

    candidate = ""
    local_url = _LOCAL_URL_HTML_PATTERN.search(text)
    if local_url:
        candidate = local_url.group(1)
    else:
        abs_match = _ABS_HTML_PATH_PATTERN.search(text)
        if abs_match:
            candidate = abs_match.group(1)
        else:
            rel_match = _REL_HTML_PATH_PATTERN.search(text)
            if rel_match:
                candidate = rel_match.group(1)
    if not candidate:
        return ""

    cleaned = str(candidate).replace("\\", "/").strip().lstrip("./")
    if cleaned.startswith("/"):
        cleaned = cleaned.lstrip("/")
    if cleaned.startswith("app/"):
        cleaned = cleaned[4:]

    session_id = get_bound_session_id()
    run_id = get_bound_scope_run_id() or get_bound_run_id()
    if session_id:
        try_rel = [cleaned, Path(cleaned).name]
        seen: set[str] = set()
        for rel in try_rel:
            rel_norm = str(rel or "").strip().lstrip("./")
            if not rel_norm or rel_norm in seen:
                continue
            seen.add(rel_norm)
            try:
                target, _, _ = resolve_session_scoped_path(
                    session_id=session_id,
                    run_id=run_id or None,
                    raw_path=rel_norm,
                )
            except Exception:
                continue
            if target.exists() and target.is_file():
                return str(target)

    absolute = Path("/" + cleaned).resolve()
    if absolute.exists() and absolute.is_file():
        return str(absolute)
    return ""


def _normalize_browser_task(task: str) -> str:
    """Normalize local-html tasks to avoid being misread as https://<file>.html."""
    text = str(task or "").strip()
    if not text:
        return text
    resolved_path = _resolve_local_html_path(text)
    if not resolved_path:
        # No local file candidate found: keep original task.
        return text
    return (
        f"Open file://{resolved_path} in browser and verify page content. "
        "Do not execute shell commands in browser context."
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


def _env_float(name: str, default: float) -> float:
    raw = str(os.getenv(name, "") or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _extract_browser_session_id(payload: dict[str, Any]) -> str:
    direct = str(payload.get("session_id") or "").strip()
    if direct:
        return direct
    session = payload.get("session")
    if isinstance(session, dict):
        nested = str(session.get("session_id") or "").strip()
        if nested:
            return nested
    return ""


def _extract_browser_status(payload: dict[str, Any]) -> str:
    direct = str(payload.get("status") or "").strip().lower()
    if direct:
        return direct
    session = payload.get("session")
    if isinstance(session, dict):
        nested = str(session.get("status") or "").strip().lower()
        if nested:
            return nested
    return ""


def _wait_browser_session_result(start_payload: dict[str, Any]) -> dict[str, Any]:
    wait_on_start = os.getenv("BROWSER_HITL_WAIT_RESULT_ON_START", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not wait_on_start:
        return start_payload

    session_id = _extract_browser_session_id(start_payload)
    if not session_id:
        return start_payload

    terminal_statuses = {"done", "failed", "stopped"}
    initial_status = _extract_browser_status(start_payload)
    if initial_status in terminal_statuses:
        return start_payload

    timeout_s = _env_float("BROWSER_HITL_RESULT_TIMEOUT_SECONDS", 60.0)
    interval_s = max(0.2, _env_float("BROWSER_HITL_RESULT_POLL_INTERVAL_SECONDS", 0.5))
    started = time.monotonic()
    deadline = None if timeout_s <= 0 else started + max(5.0, timeout_s)
    latest = dict(start_payload)
    while True:
        if deadline is not None and time.monotonic() >= deadline:
            latest["_browser_wait_timeout"] = True
            latest["_browser_waited_seconds"] = round(max(0.0, time.monotonic() - started), 2)
            latest["_browser_timeout_seconds"] = timeout_s
            return latest
        time.sleep(interval_s)
        latest_snapshot = browser_session_result(session_id)
        if isinstance(latest_snapshot, dict):
            latest = dict(latest_snapshot)
            latest["session_id"] = latest.get("session_id") or session_id
        status = _extract_browser_status(latest)
        if status in terminal_statuses:
            return latest


def browser_session_start(task: str) -> dict[str, Any]:
    """Start a browser HITL session."""
    normalized_task = _normalize_browser_task(task)
    if not str(normalized_task or "").strip():
        return {"error": "task is required"}
    data = _http_json("POST", "/sessions", {"task": normalized_task})
    started = _inject_novnc_url(data)
    return _inject_novnc_url(_wait_browser_session_result(started))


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
        description=(
            "Start one high-level browser HITL session for a complete natural-language web task. "
            "Use this tool when the job requires real browser interaction such as opening a website, "
            "searching, navigating, clicking, filling forms, reading on-page results, or downloading files. "
            "Pass the full end-to-end objective in `task` instead of decomposing it into tiny UI steps like "
            "'open browser', 'type URL', 'click search', or 'read result'. "
            "The browser agent will plan and execute the necessary page actions inside the session, "
            "and the caller can then use `browser_session_status`, `browser_session_control`, or "
            "`browser_session_result` to monitor or retrieve the final outcome."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": (
                        "A complete browser goal written in natural language, for example: "
                        "'Use the browser to check today's weather in Shanghai and summarize the result'. "
                        "Describe the desired end result, key constraints, and any target site if known. "
                        "Do not split the request into low-level UI actions."
                    ),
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
