"""OpenAI JSON Schema 输出处理工具。

用途：
- 提供统一的 JSON 解析/校验入口
- 在使用 response_format=json_schema 时，做最后一道解析校验
- 在解析失败时，构造带错误信息的重试输入
"""
from __future__ import annotations

import json
from typing import Any, Callable, Type

from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel



def parse_json(text: str) -> Any:
    """解析模型输出为 JSON。

    说明：
    - text 应为模型输出的原始字符串
    - 解析失败会抛出 json.JSONDecodeError
    """
    return json.loads(text)


def build_pydantic_parser(schema: Type[BaseModel]) -> PydanticOutputParser:
    """根据 Pydantic schema 构建输出解析器。"""
    return PydanticOutputParser(pydantic_object=schema)


def parse_with_parser(parser: PydanticOutputParser, raw_text: str) -> Any:
    """使用 PydanticOutputParser 解析并校验模型输出。"""
    return parser.parse(raw_text)


def build_retry_input(user_input: str, error_message: str, last_output: str) -> str:
    """构造带错误信息的重试输入，指导模型纠正输出。"""
    return (
        f"{user_input}\n\n"
        f"上一次输出无法解析为 JSON。\n"
        f"错误信息：{error_message}\n"
        f"上一次输出：{last_output}\n\n"
        "请修正并严格输出 JSON。"
    )


def parse_json_with_retry(
    invoke_fn: Callable[[], str],
    *,
    max_retries: int = 1,
) -> Any:
    """调用模型并解析 JSON，失败可重试。

    参数：
    - invoke_fn: 不带参数的调用函数，返回模型输出文本
      示例：lambda: agent.invoke(input_text)
    - max_retries: 解析失败时的重试次数（默认 1 次）
    """
    last_err: Exception | None = None
    for _ in range(max_retries + 1):
        try:
            return parse_json(invoke_fn())
        except Exception as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    raise RuntimeError("parse_json_with_retry: unexpected error")
