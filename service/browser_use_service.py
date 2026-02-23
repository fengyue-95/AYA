"""browser_use 服务封装（结构化 JSON 输出）。

提供统一入口执行浏览器任务，并返回结构化 JSON 或 Pydantic 对象。
"""
from __future__ import annotations

import asyncio
import os
import random
from typing import Any, Type

from dotenv import load_dotenv
from pydantic import BaseModel

from util.browser_use_schema import (
    build_extraction_schema,
    extract_structured_from_history,
    parse_structured_result,
    validate_with_schema,
)

load_dotenv()

DEFAULT_MODEL = (os.getenv("BROWSER_USE_MODEL") or "").strip() or None
DEFAULT_BASE_URL = (os.getenv("BROWSER_USE_BASE_URL") or "").strip() or None
DEFAULT_API_KEY = (os.getenv("BROWSER_USE_API_KEY") or "").strip() or None
DEFAULT_HEADLESS = os.getenv("BROWSER_USE_HEADLESS", "true").lower() in (
    "1",
    "true",
    "yes",
)
DEFAULT_STEP_TIMEOUT = int(os.getenv("BROWSER_USE_STEP_TIMEOUT", "180"))
DEFAULT_MAX_STEPS = int(os.getenv("BROWSER_USE_MAX_STEPS", "200"))
DEFAULT_JSON_RETRIES = int(os.getenv("BROWSER_USE_JSON_MAX_RETRIES", "1"))


def _load_browser_use_sdk() -> tuple[Any, Any, Any]:
    """懒加载 browser-use SDK，避免在模块导入阶段硬失败。"""
    try:
        from browser_use import Agent  # type: ignore
        from browser_use.browser.profile import BrowserProfile  # type: ignore
        from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI  # type: ignore
    except Exception as exc:
        raise ValueError(
            "browser-use SDK is unavailable. Please install and verify package `browser-use`."
        ) from exc
    return Agent, BrowserProfile, BrowserChatOpenAI


def resolve_browser_use_llm_config(
    *,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> tuple[str, str, str]:
    """解析 browser-use 的 LLM 配置。

    仅使用 browser-use 专用配置：
    - 显式传入参数优先
    - 否则读取 BROWSER_USE_MODEL / BROWSER_USE_BASE_URL / BROWSER_USE_API_KEY
    - 不再回退到 OPENAI_* 环境变量
    """
    resolved_model = (model or DEFAULT_MODEL or "").strip()
    resolved_base_url = (base_url or DEFAULT_BASE_URL or "").strip()
    resolved_api_key = (api_key or DEFAULT_API_KEY or "").strip()

    missing: list[str] = []
    if not resolved_model:
        missing.append("BROWSER_USE_MODEL")
    if not resolved_base_url:
        missing.append("BROWSER_USE_BASE_URL")
    if not resolved_api_key:
        missing.append("BROWSER_USE_API_KEY")
    if missing:
        raise ValueError(
            "browser-use llm config missing: "
            + ", ".join(missing)
            + ". Only BROWSER_USE_* configs are supported."
        )
    return resolved_model, resolved_base_url, resolved_api_key


async def run_browser_task(
    task: str,
    *,
    schema: Type[BaseModel] | BaseModel | None = None,
    extraction_schema: dict | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    headless: bool = DEFAULT_HEADLESS,
    step_timeout: int = DEFAULT_STEP_TIMEOUT,
    max_steps: int = DEFAULT_MAX_STEPS,
    json_max_retries: int = DEFAULT_JSON_RETRIES,
    min_action_delay_seconds: float = 1.0,
    max_action_delay_seconds: float = 2.0,
) -> Any:
    """执行浏览器任务并返回结构化结果。

    参数说明：
    - task: 任务描述文本
    - schema: Pydantic 模型（类型或实例），用于结构化解析
    - extraction_schema: 直接传入 JSON Schema（优先级高于 schema）
    - model/base_url/api_key: LLM 配置
    - headless: 是否无头运行浏览器
    - step_timeout: 单步超时（秒）
    - max_steps: 最大执行步数
    """
    resolved_model, resolved_base_url, resolved_api_key = resolve_browser_use_llm_config(
        model=model,
        base_url=base_url,
        api_key=api_key,
    )
    Agent, BrowserProfile, BrowserChatOpenAI = _load_browser_use_sdk()

    # 优先使用显式的 extraction_schema；否则由 schema 自动生成
    if extraction_schema is None and schema is not None:
        extraction_schema = build_extraction_schema(schema)

    # 传入 Pydantic 类型给 browser_use（用于自动设置 extraction_schema）
    output_model_schema = None
    if schema is not None:
        output_model_schema = schema.__class__ if isinstance(schema, BaseModel) else schema

    if extraction_schema is not None:
        task = (
            f"{task}\n\n"
            "请使用结构化抽取工具输出符合 schema 的 JSON。"
        )
    min_delay = max(0.0, float(min_action_delay_seconds))
    max_delay = max(0.0, float(max_action_delay_seconds))
    if max_delay < min_delay:
        min_delay, max_delay = max_delay, min_delay

    llm = BrowserChatOpenAI(
        model=resolved_model,
        api_key=resolved_api_key,
        base_url=resolved_base_url,
    )

    profile = BrowserProfile(headless=headless)

    last_err: Exception | None = None
    last_output = ""
    base_task = task

    for attempt in range(json_max_retries + 1):
        if attempt > 0:
            task = (
                f"{base_task}\n\n"
                "上一次输出无法解析为 JSON，请严格输出 JSON。\n"
                f"错误信息：{last_err}\n"
                f"上一次输出：{last_output}"
            )

        async def _step_callback(_browser_state: Any, _model_output: Any, _step_no: int) -> None:
            if max_delay > 0:
                await asyncio.sleep(random.uniform(min_delay, max_delay))

        agent = Agent(
            task=task,
            llm=llm,
            browser_profile=profile,
            extraction_schema=extraction_schema,
            output_model_schema=output_model_schema,
            step_timeout=step_timeout,
            register_new_step_callback=_step_callback,
        )

        history = await agent.run(max_steps=max_steps)
        result_text = history.final_result() or ""

        # 无结构化要求时，直接返回 browser-use 的最终文本结果。
        if extraction_schema is None and schema is None:
            return result_text

        try:
            result_data = parse_structured_result(result_text)
        except Exception as exc:
            # 回退：尝试从 history 的 extracted_content 中提取结构化结果
            result_data = extract_structured_from_history(history)
            if result_data is None:
                last_err = exc
                last_output = result_text
                continue

        if schema is not None:
            return validate_with_schema(schema, result_data)
        return result_data

    raise ValueError(
        "No structured result found after retries. "
        "Ensure the task instructs structured extraction and schema is provided."
    )
