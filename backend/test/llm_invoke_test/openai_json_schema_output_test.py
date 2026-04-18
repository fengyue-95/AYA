from __future__ import annotations

# 测试用例：OpenAI json_schema 结构化输出
from pydantic import BaseModel, Field

from backend.llm.legacy.openai_agent import OpenAIAgent


class AnswerSchema(BaseModel):
    """定义期望的 JSON 输出结构。"""

    title: str = Field(description="标题")
    summary: str = Field(description="一句话总结")
    keywords: list[str] = Field(description="关键词列表")


def main() -> None:
    # 自定义问题（可替换为你的业务问题）
    question = "请用中文概括 LangChain 的用途，并给出 3 个关键词。"

    # 定义 JSON Schema（OpenAI response_format=json_schema）
    json_schema = {
        "name": "langchain_summary",
        "schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "标题"},
                "summary": {"type": "string", "description": "一句话总结"},
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "关键词列表",
                },
            },
            "required": ["title", "summary", "keywords"],
            "additionalProperties": False,
        },
        "strict": True,
    }

    # 创建 Agent，并传入 json_schema
    agent = OpenAIAgent(
        system_prompt="你是一个严格输出 JSON 的技术助手。",
        json_schema=json_schema,
    )

    # 调用模型并解析 JSON（内部含重试）
    parsed = agent.invoke_json(
        question,
        schema=AnswerSchema,
        max_retries=1,
    )

    # 打印结果
    print("input:", question)
    print("parsed:", parsed.model_dump())


if __name__ == "__main__":
    main()
