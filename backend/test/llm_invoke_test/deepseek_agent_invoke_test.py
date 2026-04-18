from __future__ import annotations

# 测试用例：演示如何创建 DeepSeekAgent 并调用
from backend.llm.legacy.deepseek_agent import DeepSeekAgent


def main() -> None:
    # 要发送给大模型的用户输入
    input_text = "请用一句话解释什么是LangChain。"

    # 创建 Agent，同时自定义系统提示词（system_prompt）
    # 这里指定“简洁、专业的中文助手”，用于控制回答风格
    # 参数级别示例：
    # - model: "deepseek-chat"（默认）或 "deepseek-reasoner"
    # - base_url: "https://api.deepseek.com"（默认）
    # - temperature: 0.2（默认），更低更稳；更高更发散
    # - verbose: True/False，是否打印 Agent 执行过程
    # - system_prompt: 自定义系统提示词
    agent = DeepSeekAgent(
        model="deepseek-chat",
        base_url="https://api.deepseek.com",
        temperature=0.2,
        verbose=False,
        system_prompt="你是一个简洁、专业的中文助手。",
    )

    # 调用 Agent，得到模型返回
    output = agent.invoke(input_text)

    # 打印输入与输出，便于在控制台查看效果
    print("input:", input_text)
    print("output:", output)


if __name__ == "__main__":
    # 作为脚本直接运行时执行 main
    main()
