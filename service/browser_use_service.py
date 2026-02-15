"""browser_use 服务封装（结构化 JSON 输出）。

提供统一入口执行浏览器任务，并返回结构化 JSON 或 Pydantic 对象。
"""
from __future__ import annotations

import os
from typing import Any, Type

from dotenv import load_dotenv
from pydantic import BaseModel

from browser_use import Agent
from browser_use.browser.profile import BrowserProfile
from browser_use.llm.models import ChatOpenAI as BrowserChatOpenAI

from util.browser_use_schema import (
    build_extraction_schema,
    extract_structured_from_history,
    parse_structured_result,
    validate_with_schema,
)

load_dotenv()

DEFAULT_MODEL = os.getenv("BROWSER_USE_MODEL", "gpt-4o")
DEFAULT_BASE_URL = os.getenv("BROWSER_USE_BASE_URL") or os.getenv(
    "OPENAI_BASE_URL", "https://api.gpt.ge/v1/"
)
DEFAULT_API_KEY = os.getenv("BROWSER_USE_API_KEY") or os.getenv("OPENAI_API_KEY")
DEFAULT_HEADLESS = os.getenv("BROWSER_USE_HEADLESS", "true").lower() in (
    "1",
    "true",
    "yes",
)
DEFAULT_STEP_TIMEOUT = int(os.getenv("BROWSER_USE_STEP_TIMEOUT", "180"))
DEFAULT_MAX_STEPS = int(os.getenv("BROWSER_USE_MAX_STEPS", "200"))
DEFAULT_JSON_RETRIES = int(os.getenv("BROWSER_USE_JSON_MAX_RETRIES", "1"))


async def run_browser_task(
    task: str,
    *,
    schema: Type[BaseModel] | BaseModel | None = None,
    extraction_schema: dict | None = None,
    model: str = DEFAULT_MODEL,
    base_url: str = DEFAULT_BASE_URL,
    api_key: str | None = DEFAULT_API_KEY,
    headless: bool = DEFAULT_HEADLESS,
    step_timeout: int = DEFAULT_STEP_TIMEOUT,
    max_steps: int = DEFAULT_MAX_STEPS,
    json_max_retries: int = DEFAULT_JSON_RETRIES,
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
    if not api_key:
        raise ValueError("OPENAI_API_KEY or BROWSER_USE_API_KEY is not set")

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

    llm = BrowserChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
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

        agent = Agent(
            task=task,
            llm=llm,
            browser_profile=profile,
            extraction_schema=extraction_schema,
            output_model_schema=output_model_schema,
            step_timeout=step_timeout,
        )

        history = await agent.run(max_steps=max_steps)
        result_text = history.final_result() or ""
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
