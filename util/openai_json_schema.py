"""OpenAI JSON Schema 构建工具。

用途：
- 从 Pydantic 模型生成 OpenAI response_format 所需的 json_schema 结构
"""
from __future__ import annotations

from typing import Type

from pydantic import BaseModel


def build_openai_json_schema(
    schema: Type[BaseModel],
    *,
    name: str | None = None,
    strict: bool = True,
) -> dict:
    """将 Pydantic 模型转换为 OpenAI response_format 的 json_schema。

    兼容 Pydantic v1/v2：
    - v2: model.model_json_schema()
    - v1: model.schema()
    """
    if hasattr(schema, "model_json_schema"):
        raw_schema = schema.model_json_schema()  # Pydantic v2
    else:
        raw_schema = schema.schema()  # Pydantic v1

    return {
        "name": name or schema.__name__,
        "schema": raw_schema,
        "strict": strict,
    }
