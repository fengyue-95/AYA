"""DeepSeek JSON 输出约束与结构化校验工具。

用途：
- 为 prompt 追加“必须输出严格 JSON”的强制约束
 - 提供基于 Pydantic 的结构化校验解析方法
"""
from __future__ import annotations

import json
from typing import Any, Type

from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel

# 统一的 JSON 强制输出提示词（可复用）
JSON_ENFORCE_PROMPT = (
    "你必须只输出严格 JSON（不包含多余文本、注释或代码块），"
    "字段必须完全符合给定 schema"
)


def merge_system_prompt(base_prompt: str | None) -> str:
    """拼接 system prompt，强制要求模型只输出 JSON。

    参数：
    - base_prompt: 原始系统提示词（可为 None）

    返回：
    - 拼接后的 system prompt（必包含 JSON 强约束）
    """
    if base_prompt:
        return f"{base_prompt}\n{JSON_ENFORCE_PROMPT}"
    return JSON_ENFORCE_PROMPT


def append_json_enforce_to_input(user_input: str) -> str:
    """在用户输入尾部追加 JSON 强约束提示。

    当使用自定义 prompt_template 时，可用此方法保证约束仍被注入。
    """
    return f"{user_input}\n\n{JSON_ENFORCE_PROMPT}"


def parse_json(text: str) -> Any:
    """解析模型输出为 JSON。"""
    return json.loads(text)


def build_retry_input(user_input: str, error_message: str, last_output: str) -> str:
    """构造带错误信息的重试输入，指导模型纠正输出。"""
    return (
        f"{user_input}\n\n"
        f"上一次输出无法解析为 JSON。\n"
        f"错误信息：{error_message}\n"
        f"上一次输出：{last_output}\n\n"
        f"{JSON_ENFORCE_PROMPT}"
    )


def build_pydantic_parser(schema: Type[BaseModel]) -> PydanticOutputParser:
    """根据 Pydantic schema 构建输出解析器。"""
    return PydanticOutputParser(pydantic_object=schema)


def parse_with_parser(parser: PydanticOutputParser, raw_text: str) -> Any:
    """使用 PydanticOutputParser 解析并校验模型输出。

    参数：
    - parser: 由 build_pydantic_parser 生成的解析器
    - raw_text: 模型原始输出文本
    """
    return parser.parse(raw_text)
