#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""QwenOmniAgent 多模态输入测试（中文注释版）。"""

from __future__ import annotations

import base64

from dotenv import load_dotenv

from backend.llm.qwen_agent import QwenOmniAgent


def _tiny_png_base64() -> str:
    """生成一个 1x1 的透明 PNG（base64），避免依赖外部图片文件。"""
    # 这是一个最小 1x1 PNG 的 base64 字符串
    return (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAA"
        "AAC0lEQVR42mP8/58HAAMBAQAY3p5cAAAAAElFTkSuQmCC"
    )


def main() -> None:
    load_dotenv()

    # 初始化 Qwen 全模态 Agent
    agent = QwenOmniAgent(
        # 这里只需要文本输出
        modalities=["text"],
        # 使用流式（Qwen 全模态接口通常要求 stream=True）
        stream=True,
    )

    # 构造多模态输入：文本 + 图片（base64）
    image_b64 = _tiny_png_base64()
    image_data = [
        {
            # 直接传 base64 + mime，内部会拼成 data_url
            "data": image_b64,
            "mime": "image/png",
        }
    ]

    # 提问内容
    question = "请描述这张图片的内容。"
    print("输入问题:", question)

    # 多模态调用
    result = agent.invoke_multimodal(
        system_prompt="你是图像描述助手，请用中文回答。",
        user_text=question,
        image_data=image_data,
    )

    print("输出文本:", result.get("text"))
    print("输出音频:", result.get("audio"))
    print("Usage:", result.get("usage"))


if __name__ == "__main__":
    main()
