from __future__ import annotations

# 测试用例：验证 DeepSeek JSON 输出格式 + 自定义提问 + Schema 校验
from pydantic import BaseModel, Field

from llm.deepseek_agent import DeepSeekAgent
from util.deepseek_json_guard import build_pydantic_parser


class AnswerSchema(BaseModel):
    """定义期望的 JSON 输出结构。"""

    title: str = Field(description="标题，简短概括问题")
    summary: str = Field(description="一句话总结")
    keywords: list[str] = Field(description="关键词列表")


def main() -> None:
    # 自定义问题（可改成你的业务问题）
    question = "请用中文概括 LangChain 的用途，并给出 3 个关键词。"

    # 创建 Agent（已内置 JSON 强制输出与 system_prompt 约束）
    agent = DeepSeekAgent(system_prompt="你是一个严格输出 JSON 的技术助手。")

    # 构造 Pydantic 解析器与格式说明
    parser = build_pydantic_parser(AnswerSchema)
    format_instructions = parser.get_format_instructions()

    # 将格式说明拼接到问题后，指导模型输出符合 Schema 的 JSON
    input_text = f"""{question}\n\n{format_instructions}"""

    # 调用模型
    raw_output = agent.invoke(input_text)

    # 解析并校验 JSON 输出
    parsed = parser.parse(raw_output)

    # 打印原始输出与解析结果
    print("input:", input_text)
    print("raw_output:", raw_output)
    print("parsed:", parsed.model_dump())


if __name__ == "__main__":
    main()
