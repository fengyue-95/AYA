from __future__ import annotations

from langchain_core.tools import tool

from backend.llm.legacy.openai_agent_tools import OpenAIToolsAgent


@tool
def add(a: int, b: int) -> int:
    """返回两个整数之和。"""

    return a + b


def main() -> None:
    # 要发送给模型的用户输入（提示模型调用工具）
    input_text = "请调用 add 工具计算 21 + 21，并给出结果。"
    agent = OpenAIToolsAgent(
        tools=[add],
        system_prompt="你是一个简洁、专业的中文助手，优先使用工具完成计算。",
    )
    output = agent.invoke(input_text)
    # 打印输入与输出，便于在控制台查看效果
    print("input:", input_text)
    print("output:", output)


if __name__ == "__main__":
    main()
