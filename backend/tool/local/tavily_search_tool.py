"""Local tool for web search via Tavily API."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from backend.service.common.tool_loader import ToolSpec


_DEFAULT_HTTP_TIMEOUT = 25
_TAVILY_SEARCH_URL = "https://api.tavily.com/search"


def _parse_positive_int(
    value: Any,
    *,
    default: int,
    min_value: int = 1,
    max_value: int = 200,
) -> tuple[int | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        parsed = default
    else:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None, f"参数必须是整数: {value}"
    if parsed < min_value or parsed > max_value:
        return None, f"参数范围非法: {parsed}（允许范围 {min_value}-{max_value}）"
    return parsed, None


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    return bool(default)


def _http_post_json(url: str, *, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "AYA/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8")
        data = json.loads(text)
        if isinstance(data, dict):
            return data
        raise RuntimeError("响应 JSON 非对象结构")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")
        except Exception:  # noqa: BLE001
            detail = str(exc.reason or "")
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"请求失败: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"响应 JSON 解析失败: {exc}") from exc


def _normalize_topic(value: Any) -> str:
    text = str(value or "general").strip().lower() or "general"
    if text not in {"general", "news"}:
        return "general"
    return text


def _normalize_depth(value: Any) -> str:
    text = str(value or "basic").strip().lower() or "basic"
    if text not in {"basic", "advanced"}:
        return "basic"
    return text


def _normalize_results(rows: Any, *, include_raw_content: bool) -> list[dict[str, Any]]:
    items = rows if isinstance(rows, list) else []
    normalized: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict):
            continue
        score_raw = row.get("score")
        score: float | None = None
        try:
            if score_raw is not None:
                score = float(score_raw)
        except (TypeError, ValueError):
            score = None
        item: dict[str, Any] = {
            "title": str(row.get("title") or ""),
            "url": str(row.get("url") or ""),
            "content": str(row.get("content") or ""),
            "score": score,
            "published_date": str(row.get("published_date") or ""),
        }
        if include_raw_content:
            item["raw_content"] = str(row.get("raw_content") or "")
        normalized.append(item)
    return normalized


def tavily_search(
    query: str,
    max_results: int = 5,
    search_depth: str = "basic",
    topic: str = "general",
    include_answer: bool = True,
    include_raw_content: bool = False,
    timeout: int = _DEFAULT_HTTP_TIMEOUT,
) -> dict[str, Any]:
    """Search the web via Tavily and return normalized result entries."""
    text_query = str(query or "").strip()
    if not text_query:
        return {"error": "query 不能为空"}

    api_key = str(os.getenv("TAVILY_API_KEY", "") or "").strip()
    if not api_key:
        return {"error": "缺少 API Key，请配置环境变量: TAVILY_API_KEY"}

    max_results_value, max_results_error = _parse_positive_int(
        max_results,
        default=5,
        min_value=1,
        max_value=20,
    )
    if max_results_error:
        return {"error": f"max_results 无效: {max_results_error}"}
    timeout_value, timeout_error = _parse_positive_int(
        timeout,
        default=_DEFAULT_HTTP_TIMEOUT,
        min_value=1,
        max_value=120,
    )
    if timeout_error:
        return {"error": f"timeout 无效: {timeout_error}"}

    depth = _normalize_depth(search_depth)
    search_topic = _normalize_topic(topic)
    include_answer_flag = _parse_bool(include_answer, True)
    include_raw_content_flag = _parse_bool(include_raw_content, False)

    payload = {
        "api_key": api_key,
        "query": text_query,
        "search_depth": depth,
        "topic": search_topic,
        "max_results": int(max_results_value),
        "include_answer": include_answer_flag,
        "include_raw_content": include_raw_content_flag,
        "include_images": False,
    }

    try:
        data = _http_post_json(
            _TAVILY_SEARCH_URL,
            payload=payload,
            timeout=int(timeout_value),
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": f"搜索失败: {exc}"}

    if str(data.get("error") or "").strip():
        return {"error": str(data.get("error") or "").strip()}

    results = _normalize_results(
        data.get("results"),
        include_raw_content=include_raw_content_flag,
    )
    follow_up_raw = data.get("follow_up_questions")
    follow_up_questions = (
        [str(item).strip() for item in follow_up_raw if str(item).strip()]
        if isinstance(follow_up_raw, list)
        else []
    )
    return {
        "status": "ok",
        "provider": "tavily",
        "query": text_query,
        "search_depth": depth,
        "topic": search_topic,
        "max_results": int(max_results_value),
        "count": len(results),
        "answer": str(data.get("answer") or ""),
        "follow_up_questions": follow_up_questions,
        "results": results,
    }


TOOL_SPECS = [
    ToolSpec(
        name="tavily_search",
        description="Search the public web via Tavily and return normalized result entries.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词，例如：AI 医疗影像 合规"},
                "max_results": {"type": "integer", "description": "返回条目数，默认 5，范围 1-20"},
                "search_depth": {"type": "string", "description": "搜索深度：basic / advanced，默认 basic"},
                "topic": {"type": "string", "description": "主题：general / news，默认 general"},
                "include_answer": {"type": "boolean", "description": "是否返回 Tavily answer 摘要，默认 true"},
                "include_raw_content": {"type": "boolean", "description": "是否返回 raw_content，默认 false"},
                "timeout": {"type": "integer", "description": "请求超时秒数，默认 25"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=tavily_search,
    ),
]

