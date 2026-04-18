from __future__ import annotations

# 测试用例：演示传入工具列表并调用 DeepSeekToolsAgent
from langchain_core.tools import tool

from backend.llm.legacy.deepseek_agent_tools import DeepSeekToolsAgent


@tool
def add(a: int, b: int) -> int:
    """返回两个整数之和。"""

    return a + b


def main() -> None:
    # 要发送给大模型的用户输入（提示模型调用工具）
    input_text = "请调用 add 工具计算 21 + 21，并给出结果。"

    # 创建 Agent，传入工具列表与自定义系统提示词
    agent = DeepSeekToolsAgent(
        tools=[add],
        model="deepseek-chat",
        base_url="https://api.deepseek.com",
        temperature=0.2,
        verbose=False,
        system_prompt="你是一个简洁、专业的中文助手，优先使用工具完成计算。",
    )

    # 调用 Agent，得到模型返回
    output = agent.invoke(input_text)

    # 打印输入与输出，便于在控制台查看效果
    print("input:", input_text)
    print("output:", output)


if __name__ == "__main__":
    main()
