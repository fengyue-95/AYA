"""DeepSeek Agent（基于 LangChain 1.x 风格 API）。

该模块提供一个最小可用的 Agent 封装，使用 DeepSeek 的 OpenAI 兼容接口。
特点：
- 从环境变量读取密钥与模型配置
- 支持自定义 system_prompt 或完全自定义 prompt_template
- 便于在测试或业务代码中直接调用

使用前置条件：
- 需要在 .env 或环境变量中设置：
  - DEEPSEEK_API_KEY
  - 可选：DEEPSEEK_MODEL / DEEPSEEK_BASE_URL
"""
from __future__ import annotations

import os
from typing import Any, Dict, Type

# 优先加载 .env 文件中的环境变量（依赖 python-dotenv）
from dotenv import load_dotenv

load_dotenv()

# LangChain 1.2.x 推荐的新接口
from langchain.agents import create_agent as lc_create_agent

# Prompt 相关对象在 1.2.x 位于 langchain_core.prompts
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI

from backend.service.common.langfuse_integration import get_langchain_callback

from backend.llm.legacy.deepseek_json_guard import (
    append_json_enforce_to_input,
    build_pydantic_parser,
    build_retry_input,
    merge_system_prompt,
    parse_json,
    parse_with_parser,
)

from pydantic import BaseModel

# 默认模型名称，可通过环境变量覆盖
DEFAULT_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
# DeepSeek 的 OpenAI 兼容接口基础地址，可通过环境变量覆盖
DEFAULT_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEFAULT_JSON_RETRIES = int(os.getenv("DEEPSEEK_JSON_MAX_RETRIES", "1"))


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
        json_max_retries: int = DEFAULT_JSON_RETRIES,
    ) -> None:
        """初始化 DeepSeekAgent。

        参数说明（带示例）：
        - model: 模型名称。例如 "deepseek-chat"、"deepseek-reasoner"。
          说明：该参数可通过环境变量 DEEPSEEK_MODEL 默认化。
        - base_url: DeepSeek 的 OpenAI 兼容接口地址。例如 "https://api.deepseek.com"。
          说明：该参数可通过环境变量 DEEPSEEK_BASE_URL 默认化。
        - temperature: 采样温度，控制输出随机性。例如 0.0（更稳）、0.7（更发散）。
        - verbose: 是否输出 Agent 执行细节日志。例如 True/False。
        - system_prompt: 系统提示词（不传则使用默认）。例如 "你是一个严谨的技术助手。"
          注意：如果传入 prompt_template，则 system_prompt 不会再被注入，避免重复。
        - prompt_template: 完全自定义的 Prompt 模板。例如：
          ChatPromptTemplate.from_messages([
              ("system", "你是严格的审稿助手。"),
              ("human", "{input}"),
              MessagesPlaceholder(variable_name="agent_scratchpad"),
          ])
        - json_max_retries: JSON 解析失败时的重试次数（默认读取环境变量）。
        """
        # 从环境变量读取 DeepSeek API Key（建议放在 .env 中）
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY is not set")

        # JSON 解析失败时的重试次数（仅用于 invoke_json）
        self._json_max_retries = json_max_retries

        # Langfuse 回调（若未配置则为空）
        callback = get_langchain_callback()
        callbacks = [callback] if callback else None

        # 使用 OpenAI 兼容客户端 ChatOpenAI 访问 DeepSeek 接口
        # 关键点：base_url 指向 DeepSeek 的 API 地址，model 指定模型名
        llm = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=temperature,
            # 强制 DeepSeek 以 JSON 对象返回
            model_kwargs={"response_format": {"type": "json_object"}},
            callbacks=callbacks,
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
            graph_system_prompt = merge_system_prompt(
                system_prompt or "You are a helpful assistant."
            )

        # 构建图式 Agent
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
        # 说明：
        # - messages 为对话消息数组（role/content）
        # - 最简单情况只传入一条 user 消息
        if self._prompt_template is None:
            messages = [{"role": "user", "content": input_text}]
        else:
            # 使用自定义模板生成消息列表（可包含 system/human 等）
            # 为保证 JSON 约束生效，追加提示词
            enforced_input = append_json_enforce_to_input(input_text)
            messages = self._prompt_template.format_messages(input=enforced_input)

        # 调用 graph，并取最后一条模型输出
        result: Dict[str, Any] = self._graph.invoke({"messages": messages})
        # result["messages"] 是消息列表，取最后一个模型输出
        print("deepseek_agent_result:", result)
        output_message = result["messages"][-1]
        return str(getattr(output_message, "content", ""))

    def invoke_json(
        self,
        input_text: str,
        *,
        schema: Type[BaseModel] | None = None,
        max_retries: int | None = None,
    ) -> Any:
        """调用 Agent 并解析 JSON 输出（支持错误信息反馈重试）。

        参数说明：
        - input_text: 用户输入文本
        - schema: 期望的 Pydantic Schema（可选）。传入后将自动解析为该对象
        - max_retries: 解析失败时的重试次数（默认读取配置）
        """
        retry_times = self._json_max_retries if max_retries is None else max_retries
        last_err: Exception | None = None
        last_output = ""

        # 如果传入 schema，则追加格式说明，便于模型输出匹配结构
        if schema is not None:
            parser = build_pydantic_parser(schema)
            format_instructions = parser.get_format_instructions()
            base_input = f"{input_text}\n\n{format_instructions}"
        else:
            parser = None
            base_input = input_text

        for attempt in range(retry_times + 1):
            if attempt == 0:
                raw_output = self.invoke(base_input)
            else:
                retry_input = build_retry_input(
                    base_input, str(last_err), last_output
                )
                raw_output = self.invoke(retry_input)

            try:
                if parser is None:
                    return parse_json(raw_output)
                return parse_with_parser(parser, raw_output)
            except Exception as exc:
                last_err = exc
                last_output = raw_output

        if last_err is not None:
            raise last_err
        raise RuntimeError("invoke_json: unexpected error")



# result:{'messages':
#             [HumanMessage(
#                 content='请用一句话解释什么是LangChain。',
#                 additional_kwargs={},
#                 response_metadata={},
#                 id='e1aa30b1-ccfd-4be3-b5a6-97d3a2aaa95a'),
#                 AIMessage(
#                     content='LangChain是一个用于开发由语言模型驱动的应用程序的框架，它通过模块化组件链式调用，简化了与外部数据源和工具的集成。',
#                     additional_kwargs={'refusal': None},
#                     response_metadata={'token_usage': {
#                                                         'completion_tokens': 32,
#                                                         'prompt_tokens': 21,
#                                                         'total_tokens': 53,
#                                                         'completion_tokens_details': None,
#                                                         'prompt_tokens_details': {
#                                                             'audio_tokens': None,
#                                                             'cached_tokens': 0
#                                                         },
#                                                         'prompt_cache_hit_tokens': 0,
#                                                         'prompt_cache_miss_tokens': 21
#                                                     },
#                                         'model_provider': 'openai',
#                                         'model_name': 'deepseek-chat',
#                                         'system_fingerprint': 'fp_eaab8d114b_prod0820_fp8_kvcache',
#                                         'id': 'a3074b50-03d2-4ac8-b5e0-25c3b4883cd8',
#                                         'finish_reason': 'stop',
#                                         'logprobs': None
#                                     },
#                     id='lc_run--019c607b-443a-7f10-9764-141f9032f516-0',
#                     tool_calls=[],
#                     invalid_tool_calls=[],
#                     usage_metadata=
#                     {'input_tokens': 21, 'output_tokens': 32, 'total_tokens': 53, 'input_token_details': {'cache_read': 0}, 'output_token_details': {}})]}
