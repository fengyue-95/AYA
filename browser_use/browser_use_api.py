"""browser-use 网页操控 API。

提供 HTTP 入口，基于 browser-use 框架执行网页任务并返回结构化结果。
"""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote_plus

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from service.browser_use_service import run_browser_task


router = APIRouter()


class BrowserUseRunRequest(BaseModel):
    """browser-use 运行请求。"""

    task: str = Field(description="任务描述（自然语言）")
    start_url: str | None = Field(
        default=None,
        description="可选起始 URL；有值时会先引导 Agent 打开该页面再执行任务",
    )
    extraction_schema: dict[str, Any] | None = Field(
        default=None,
        description="可选 JSON Schema，要求 Agent 输出结构化结果",
    )
    model: str | None = Field(default=None, description="可选模型名，默认读取 BROWSER_USE_MODEL")
    base_url: str | None = Field(default=None, description="可选 OpenAI-compatible base_url，默认读取 BROWSER_USE_BASE_URL")
    api_key: str | None = Field(default=None, description="可选 API key，默认读取 BROWSER_USE_API_KEY")
    headless: bool = Field(default=True, description="是否使用无头浏览器")
    step_timeout: int = Field(default=180, ge=1, le=1800, description="单步超时（秒）")
    max_steps: int = Field(default=80, ge=1, le=500, description="最大步数")
    json_max_retries: int = Field(default=1, ge=0, le=10, description="结构化解析失败重试次数")
    min_action_delay_seconds: float = Field(default=1.0, ge=0.0, le=10.0, description="每步最小缓冲时长（秒）")
    max_action_delay_seconds: float = Field(default=2.0, ge=0.0, le=20.0, description="每步最大缓冲时长（秒）")


class BrowserUseRunResponse(BaseModel):
    """browser-use 运行响应。"""

    status: str
    task: str
    result: Any


def _compose_task(task: str, start_url: str | None) -> str:
    """将 start_url 与用户任务合并为最终执行指令。"""
    goal = (task or "").strip()
    if not goal:
        return ""
    if start_url and start_url.strip():
        url = start_url.strip()
    else:
        query = quote_plus(goal)
        engine = os.getenv("BROWSER_USE_SEARCH_ENGINE", "google").strip().lower()
        if engine == "bing":
            url = f"https://www.bing.com/search?q={query}"
        elif engine == "duckduckgo":
            url = f"https://duckduckgo.com/?q={query}"
        else:
            # 默认使用 Google 搜索起步。
            url = (
                "https://www.google.com/search"
                "?hl=zh-CN&gl=us&pws=0&num=10&source=hp&q="
                f"{query}"
            )
    return (
        f"请先打开页面：{url}\n"
        f"然后完成任务：{goal}"
    )


@router.post("/browser-use/run", response_model=BrowserUseRunResponse)
async def run_browser_use_task(payload: BrowserUseRunRequest) -> BrowserUseRunResponse:
    """运行 browser-use 任务并返回结果。"""
    final_task = _compose_task(payload.task, payload.start_url)
    if not final_task:
        raise HTTPException(status_code=400, detail="task is required")

    kwargs: dict[str, Any] = {
        "task": final_task,
        "extraction_schema": payload.extraction_schema,
        "headless": payload.headless,
        "step_timeout": payload.step_timeout,
        "max_steps": payload.max_steps,
        "json_max_retries": payload.json_max_retries,
        "min_action_delay_seconds": payload.min_action_delay_seconds,
        "max_action_delay_seconds": payload.max_action_delay_seconds,
    }
    if payload.model:
        kwargs["model"] = payload.model
    if payload.base_url:
        kwargs["base_url"] = payload.base_url
    if payload.api_key is not None:
        kwargs["api_key"] = payload.api_key

    try:
        result = await run_browser_task(**kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"browser-use run failed: {exc}") from exc

    if hasattr(result, "model_dump"):
        result_payload = result.model_dump()
    else:
        result_payload = result

    return BrowserUseRunResponse(
        status="completed",
        task=final_task,
        result=result_payload,
    )
