from __future__ import annotations

# 测试用例：将 Pydantic BaseModel 转换为 OpenAI json_schema 结构
from pydantic import BaseModel, Field

from backend.llm.legacy.openai_json_schema import build_openai_json_schema


class AnswerSchema(BaseModel):
    """定义期望的 JSON 输出结构。"""

    title: str = Field(description="标题")
    summary: str = Field(description="一句话总结")
    keywords: list[str] = Field(description="关键词列表")


def main() -> None:
    # 将 Pydantic 模型转换为 OpenAI response_format=json_schema 结构
    json_schema = build_openai_json_schema(
        AnswerSchema,
        name="langchain_summary",
        strict=True,
    )

    # 打印生成的 JSON Schema（对照截图格式）
    print(json_schema)


if __name__ == "__main__":
    main()
