#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""AgentFactory 简单测试（依赖真实 API Key）。"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from backend.llm.legacy.agent_factory import AgentFactory


def main() -> None:
    load_dotenv()

    provider = os.getenv("LLM_PROVIDER", "openai")
    print("factory supported:", AgentFactory.supported())
    print("using provider:", provider)

    question = "用一句话介绍你自己。"

    if provider == "qwen":
        # Qwen 需要指定输出模态，避免音频流
        agent = AgentFactory.create("qwen", modalities=["text"], stream=True)
        result = agent.invoke(user_prompt=question)
        print("answer:", result.get("text"))
        return

    # OpenAI / DeepSeek 走统一的 invoke(str) 入口
    agent = AgentFactory.create(provider)
    result = agent.invoke(question)
    print("answer:", result)


if __name__ == "__main__":
    main()
