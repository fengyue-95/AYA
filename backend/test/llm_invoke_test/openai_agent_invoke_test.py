from __future__ import annotations

from backend.llm.legacy.openai_agent import OpenAIAgent


def main() -> None:
    # 要发送给模型的用户输入
    input_text = "请用一句话解释什么是LangChain。"

    # 创建 Agent，传入自定义系统提示词（system_prompt）
    # 这里指定“简洁、专业的中文助手”，用于控制回答风格
    agent = OpenAIAgent(system_prompt="你是一个简洁、专业的中文助手。")
    output = agent.invoke(input_text)

    # 打印输入与输出，便于在控制台查看效果
    print("input:", input_text)
    print("output:", output)


if __name__ == "__main__":
    main()
