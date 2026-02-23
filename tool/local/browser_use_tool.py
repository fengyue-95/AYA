"""browser-use 本地工具。

保留原 Playwright 工具的同时，新增 browser-use 框架工具，供本地 ToolLoader 使用。
"""
from __future__ import annotations

import asyncio
import os
import random
import threading
from typing import Any, Awaitable, Callable
from urllib.parse import quote_plus

from service.browser_use_service import (
    DEFAULT_HEADLESS,
    DEFAULT_JSON_RETRIES,
    DEFAULT_MAX_STEPS,
    DEFAULT_STEP_TIMEOUT,
    _load_browser_use_sdk,
    resolve_browser_use_llm_config,
)
from service.common.tool_loader import ToolSpec
from util.browser_use_schema import extract_structured_from_history, parse_structured_result


def _run_coro_sync(coro: Any) -> Any:
    """在同步函数中安全运行协程。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result_box: dict[str, Any] = {}
    error_box: dict[str, BaseException] = {}

    def _target() -> None:
        try:
            result_box["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            error_box["error"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join()
    if "error" in error_box:
        raise error_box["error"]
    return result_box.get("value")


def _build_default_search_url(goal: str) -> str:
    query = quote_plus(goal.strip())
    engine = os.getenv("BROWSER_USE_SEARCH_ENGINE", "google").strip().lower()
    if engine == "bing":
        return f"https://www.bing.com/search?q={query}"
    if engine == "duckduckgo":
        return f"https://duckduckgo.com/?q={query}"
    # 默认使用 Google。
    return (
        "https://www.google.com/search"
        "?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q="
        f"{query}"
    )


def _compose_task(task: str, start_url: str | None) -> str:
    text = (task or "").strip()
    if not text:
        return ""
    if start_url and start_url.strip():
        url = start_url.strip()
    else:
        url = _build_default_search_url(text)
    return f"请先打开页面：{url}\n然后完成任务：{text}"


def _dump_result(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return value


async def run_browser_use_task_async(
    *,
    task: str,
    start_url: str | None = None,
    extraction_schema: dict[str, Any] | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    headless: bool | None = None,
    step_timeout: int | None = None,
    max_steps: int | None = None,
    json_max_retries: int | None = None,
    min_action_delay_seconds: float | None = None,
    max_action_delay_seconds: float | None = None,
    on_step: Callable[[Any, Any, int], Awaitable[None] | None] | None = None,
) -> dict[str, Any]:
    """browser-use 异步执行核心（支持步骤回调）。"""
    final_task = _compose_task(task, start_url)
    if not final_task:
        raise ValueError("task 不能为空。")

    Agent, BrowserProfile, BrowserChatOpenAI = _load_browser_use_sdk()
    resolved_model, resolved_base_url, resolved_api_key = resolve_browser_use_llm_config(
        model=model,
        base_url=base_url,
        api_key=api_key,
    )
    llm = BrowserChatOpenAI(
        model=resolved_model,
        api_key=resolved_api_key,
        base_url=resolved_base_url,
    )
    profile = BrowserProfile(headless=DEFAULT_HEADLESS if headless is None else bool(headless))
    timeout = step_timeout if step_timeout is not None else DEFAULT_STEP_TIMEOUT
    steps = max_steps if max_steps is not None else DEFAULT_MAX_STEPS
    retries = json_max_retries if json_max_retries is not None else DEFAULT_JSON_RETRIES
    min_delay = 1.0 if min_action_delay_seconds is None else max(0.0, float(min_action_delay_seconds))
    max_delay = 2.0 if max_action_delay_seconds is None else max(0.0, float(max_action_delay_seconds))
    if max_delay < min_delay:
        min_delay, max_delay = max_delay, min_delay

    run_task = final_task
    if extraction_schema is not None:
        run_task = (
            f"{run_task}\n\n"
            "请使用结构化抽取工具输出符合 schema 的 JSON。"
        )

    last_err: Exception | None = None
    last_output = ""
    base_task = run_task
    for attempt in range(retries + 1):
        if attempt > 0:
            run_task = (
                f"{base_task}\n\n"
                "上一次输出无法解析为 JSON，请严格输出 JSON。\n"
                f"错误信息：{last_err}\n"
                f"上一次输出：{last_output}"
            )

        async def _on_step(browser_state, model_output, step_no: int) -> None:
            if on_step is not None:
                maybe = on_step(browser_state, model_output, step_no)
                if asyncio.iscoroutine(maybe):
                    await maybe
            # 模拟真人节奏：每一步后加入随机缓冲，减少过快连续操作。
            if max_delay > 0:
                await asyncio.sleep(random.uniform(min_delay, max_delay))

        agent = Agent(
            task=run_task,
            llm=llm,
            browser_profile=profile,
            extraction_schema=extraction_schema,
            step_timeout=max(1, int(timeout)),
            register_new_step_callback=_on_step,
        )
        history = await agent.run(max_steps=max(1, int(steps)))
        result_text = history.final_result() or ""
        if extraction_schema is None:
            return {
                "status": "completed",
                "task": final_task,
                "result": {"text": result_text},
            }
        try:
            if result_text:
                data = parse_structured_result(result_text)
            else:
                data = extract_structured_from_history(history)
            return {
                "status": "completed",
                "task": final_task,
                "result": _dump_result(data),
            }
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            last_output = result_text
            continue

    raise ValueError(
        "No structured result found after retries. "
        "Ensure extraction_schema is valid and task can produce JSON."
    )


def browser_use_run_tool(
    task: str,
    start_url: str | None = None,
    extraction_schema: dict[str, Any] | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    headless: bool = True,
    step_timeout: int = 180,
    max_steps: int = 80,
    json_max_retries: int = 1,
    min_action_delay_seconds: float = 1.0,
    max_action_delay_seconds: float = 2.0,
) -> dict[str, Any]:
    """执行 browser-use 网页任务。"""
    try:
        return _run_coro_sync(
            run_browser_use_task_async(
                task=task,
                start_url=start_url,
                extraction_schema=extraction_schema,
                model=model,
                base_url=base_url,
                api_key=api_key,
                headless=headless,
                step_timeout=step_timeout,
                max_steps=max_steps,
                json_max_retries=json_max_retries,
                min_action_delay_seconds=min_action_delay_seconds,
                max_action_delay_seconds=max_action_delay_seconds,
            )
        )
    except Exception as exc:  # noqa: BLE001
        return {"error": f"browser_use_run_failed: {exc}"}


def browser_use_observe_tool(
    start_url: str,
    max_elements: int = 20,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    headless: bool = True,
    step_timeout: int = 180,
    max_steps: int = 20,
    json_max_retries: int = 1,
    min_action_delay_seconds: float = 1.0,
    max_action_delay_seconds: float = 2.0,
) -> dict[str, Any]:
    """基于 browser-use 观察页面并返回结构化元素摘要。"""
    try:
        url = (start_url or "").strip()
        if not url:
            raise ValueError("start_url 不能为空。")

        capped_max = max(1, min(int(max_elements), 80))
        extraction_schema = {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "title": {"type": "string"},
                "elements": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "text": {"type": "string"},
                            "href": {"type": "string"},
                        },
                        "required": ["type", "text", "href"],
                    },
                },
            },
            "required": ["url", "title", "elements"],
        }
        task = (
            "请观察当前网页并输出结构化结果：\n"
            f"1) url 填当前页面 URL；2) title 填页面标题；\n"
            f"3) elements 返回最多 {capped_max} 个可交互元素（链接/按钮/输入框），"
            "每项包含 type/text/href。"
        )
        result = browser_use_run_tool(
            task=task,
            start_url=url,
            extraction_schema=extraction_schema,
            model=model,
            base_url=base_url,
            api_key=api_key,
            headless=headless,
            step_timeout=step_timeout,
            max_steps=max_steps,
            json_max_retries=json_max_retries,
            min_action_delay_seconds=min_action_delay_seconds,
            max_action_delay_seconds=max_action_delay_seconds,
        )
        if "error" in result:
            return {"error": f"browser_use_observe_failed: {result['error']}"}

        payload = result.get("result") or {}
        elements = payload.get("elements") if isinstance(payload, dict) else None
        if not isinstance(elements, list):
            elements = []
        return {
            "url": payload.get("url", url) if isinstance(payload, dict) else url,
            "title": payload.get("title", "") if isinstance(payload, dict) else "",
            "element_count": len(elements),
            "elements": elements[:capped_max],
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": f"browser_use_observe_failed: {exc}"}


TOOL_SPECS = [
    ToolSpec(
        name="browser_use_run",
        description="使用 browser-use 框架执行网页任务并返回结果。",
        input_schema={
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "任务目标（必填）"},
                "start_url": {"type": "string", "description": "可选起始页面 URL"},
                "extraction_schema": {"type": "object", "description": "可选结构化 JSON Schema"},
                "model": {"type": "string", "description": "可选模型名"},
                "base_url": {"type": "string", "description": "可选 OpenAI-compatible base_url"},
                "api_key": {"type": "string", "description": "可选 API key"},
                "headless": {"type": "boolean", "description": "是否无头运行"},
                "step_timeout": {"type": "integer", "description": "单步超时（秒）"},
                "max_steps": {"type": "integer", "description": "最大步数"},
                "json_max_retries": {"type": "integer", "description": "结构化解析失败重试次数"},
                "min_action_delay_seconds": {"type": "number", "description": "每步最小缓冲时长（秒）"},
                "max_action_delay_seconds": {"type": "number", "description": "每步最大缓冲时长（秒）"},
            },
            "required": ["task"],
            "additionalProperties": False,
        },
        handler=browser_use_run_tool,
    ),
    ToolSpec(
        name="browser_use_observe",
        description="使用 browser-use 观察页面并返回结构化元素摘要。",
        input_schema={
            "type": "object",
            "properties": {
                "start_url": {"type": "string", "description": "页面 URL（必填）"},
                "max_elements": {"type": "integer", "description": "最多返回元素数量"},
                "model": {"type": "string", "description": "可选模型名"},
                "base_url": {"type": "string", "description": "可选 OpenAI-compatible base_url"},
                "api_key": {"type": "string", "description": "可选 API key"},
                "headless": {"type": "boolean", "description": "是否无头运行"},
                "step_timeout": {"type": "integer", "description": "单步超时（秒）"},
                "max_steps": {"type": "integer", "description": "最大步数"},
                "json_max_retries": {"type": "integer", "description": "结构化解析失败重试次数"},
                "min_action_delay_seconds": {"type": "number", "description": "每步最小缓冲时长（秒）"},
                "max_action_delay_seconds": {"type": "number", "description": "每步最大缓冲时长（秒）"},
            },
            "required": ["start_url"],
            "additionalProperties": False,
        },
        handler=browser_use_observe_tool,
    ),
]
