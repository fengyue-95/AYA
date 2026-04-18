#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""QwenOmniAgent 测试用例（文本输出）。"""

from __future__ import annotations

from dotenv import load_dotenv

from backend.llm.qwen_agent import QwenOmniAgent


def main() -> None:
    load_dotenv()

    agent = QwenOmniAgent(
        # 只要文本输出即可，避免音频流
        modalities=["text"],
        stream=True,
    )

    question = "用一句话介绍你自己。"
    print("输入问题:", question)

    result = agent.invoke(user_prompt=question)
    print("输出文本:", result.get("text"))
    print("输出音频:", result.get("audio"))
    print("Usage:", result.get("usage"))


if __name__ == "__main__":
    main()
