"""browser_use 结构化输出工具。

用途：
- 将 Pydantic 模型转换为 browser_use 可用的 extraction_schema
- 解析 browser_use 的 <structured_result> 输出为 JSON
- 用 Pydantic 做结构化校验与对象解析
"""
from __future__ import annotations

import json
import re
from typing import Any, Type

from pydantic import BaseModel

STRUCTURED_PATTERN = re.compile(
    r"<structured_result>\\s*(\\{.*?\\})\\s*</structured_result>",
    re.DOTALL,
)


def build_extraction_schema(schema: Type[BaseModel] | BaseModel) -> dict:
    """将 Pydantic 模型转换为 browser_use 的 extraction_schema。"""
    model_cls: Type[BaseModel]
    if isinstance(schema, BaseModel):
        model_cls = schema.__class__
    else:
        model_cls = schema

    if hasattr(model_cls, "model_json_schema"):
        return model_cls.model_json_schema()  # Pydantic v2
    return model_cls.schema()  # Pydantic v1


def parse_structured_result(text: str) -> dict:
    """解析 browser_use 输出中的 JSON 结构。

    支持两种格式：
    1) 直接返回 JSON 字符串
    2) 包含 <structured_result>...</structured_result> 标签的文本
    3) 夹杂其它文本时，尝试截取首尾大括号内的 JSON
    """
    if not text or not text.strip():
        raise ValueError("structured_result is empty")

    match = STRUCTURED_PATTERN.search(text or "")
    if match:
        return json.loads(match.group(1))
    try:
        return json.loads(text)
    except Exception:
        # 尝试截取首尾大括号之间的内容
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def validate_with_schema(
    schema: Type[BaseModel] | BaseModel,
    data: dict,
) -> BaseModel:
    """使用 Pydantic schema 校验并返回对象。"""
    model_cls: Type[BaseModel]
    if isinstance(schema, BaseModel):
        model_cls = schema.__class__
    else:
        model_cls = schema

    if hasattr(model_cls, "model_validate"):
        return model_cls.model_validate(data)  # Pydantic v2
    return model_cls.parse_obj(data)  # Pydantic v1


def extract_structured_from_history(history: Any) -> dict | None:
    """从 AgentHistoryList 中提取结构化结果（若存在）。"""
    if history is None or not hasattr(history, "history"):
        return None

    last_success: dict | None = None
    for item in history.history:
        if not hasattr(item, "result"):
            continue
        for action in item.result:
            content = getattr(action, "extracted_content", None)
            if not content:
                continue
            if "<structured_result>" not in content:
                continue
            try:
                last_success = parse_structured_result(content)
            except Exception:
                continue

    return last_success
