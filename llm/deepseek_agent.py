"""DeepSeek Agent（基于 LangChain 1.x 风格 API）。

该模块提供一个最小可用的 Agent 封装，使用 DeepSeek 的 OpenAI 兼容接口。
特点：
- 从环境变量读取密钥与模型配置
- 支持自定义 system_prompt 或完全自定义 prompt_template
- 便于在测试或业务代码中直接调用
"""
from __future__ import annotations

import os
from typing import Any, Dict

# 优先加载 .env 文件中的环境变量（依赖 python-dotenv）
from dotenv import load_dotenv

load_dotenv()

# LangChain 1.2.x 推荐的新接口
from langchain.agents import create_agent as lc_create_agent

# Prompt 相关对象在 1.2.x 位于 langchain_core.prompts
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI

# 默认模型名称，可通过环境变量覆盖
DEFAULT_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
# DeepSeek 的 OpenAI 兼容接口基础地址，可通过环境变量覆盖
DEFAULT_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


class DeepSeekAgent:
    """最小化 DeepSeek Agent 封装，支持自定义提示词。"""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        temperature: float = 0.2,
        verbose: bool = False,
        system_prompt: str | None = None,
        prompt_template: ChatPromptTemplate | None = None,
    ) -> None:
        """初始化 DeepSeekAgent。

        参数说明（带示例）：
        - model: 模型名称。例如 "deepseek-chat"、"deepseek-reasoner"。
        - base_url: DeepSeek 的 OpenAI 兼容接口地址。例如 "https://api.deepseek.com"。
        - temperature: 采样温度，控制输出随机性。例如 0.0（更稳）、0.7（更发散）。
        - verbose: 是否输出 Agent 执行细节日志。例如 True/False。
        - system_prompt: 系统提示词（不传则使用默认）。例如 "你是一个严谨的技术助手。"
        - prompt_template: 完全自定义的 Prompt 模板。例如：
          ChatPromptTemplate.from_messages([
              ("system", "你是严格的审稿助手。"),
              ("human", "{input}"),
              MessagesPlaceholder(variable_name="agent_scratchpad"),
          ])
        """
        # 从环境变量读取 DeepSeek API Key（建议放在 .env 中）
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY is not set")

        # 使用 OpenAI 兼容客户端 ChatOpenAI 访问 DeepSeek 接口
        # 关键点：base_url 指向 DeepSeek 的 API 地址，model 指定模型名
        llm = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=temperature,
        )

        # 默认不配置任何工具（tools），后续需要时可扩展
        tools = []

        # 保存自定义模板，供 invoke 时生成消息列表
        self._prompt_template = prompt_template

        # LangChain 1.2+：使用 create_agent 构建图（graph）
        # 注意：如果传入 prompt_template，则认为你已经自定义了 system 信息，
        # 这里不再重复注入 system_prompt，避免重复系统提示词
        if prompt_template is not None:
            graph_system_prompt = None
        else:
            graph_system_prompt = system_prompt or "You are a helpful assistant."

        self._graph = lc_create_agent(
            model=llm,
            tools=tools,
            system_prompt=graph_system_prompt,
            debug=verbose,
        )

    def invoke(self, input_text: str) -> str:
        """调用 Agent 并返回输出文本。

        参数说明（带示例）：
        - input_text: 用户输入文本。例如 "用一句话解释 LangChain 是什么？"
        """
        # LangChain 1.2+：graph 输入为 messages 列表
        if self._prompt_template is None:
            messages = [{"role": "user", "content": input_text}]
        else:
            # 使用自定义模板生成消息列表（可包含 system/human 等）
            messages = self._prompt_template.format_messages(input=input_text)

        result: Dict[str, Any] = self._graph.invoke({"messages": messages})
        # result["messages"] 是消息列表，取最后一个模型输出
        output_message = result["messages"][-1]
        return str(getattr(output_message, "content", ""))
