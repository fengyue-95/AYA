"""OpenAI Agent（不带工具，支持自定义提示词）。

基于 LangChain 1.2.x 的 create_agent 图式接口。

使用前置条件：
- 需要在 .env 或环境变量中设置：
  - OPENAI_API_KEY
  - 可选：OPENAI_MODEL / OPENAI_BASE_URL
"""
from __future__ import annotations

import os
from typing import Any, Dict, Type

from dotenv import load_dotenv
from langchain.agents import create_agent as lc_create_agent
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI

from backend.service.common.langfuse_integration import get_langchain_callback

from backend.llm.legacy.openai_json_guard import (
    build_pydantic_parser,
    build_retry_input,
    parse_json,
    parse_with_parser,
)

from pydantic import BaseModel

# 加载 .env（读取 OPENAI_API_KEY / OPENAI_BASE_URL 等）
load_dotenv()

# 默认模型与基础地址（可通过环境变量覆盖）
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
DEFAULT_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.gpt.ge/v1/")
DEFAULT_JSON_RETRIES = int(os.getenv("OPENAI_JSON_MAX_RETRIES", "1"))


class OpenAIAgent:
    """支持自定义 system_prompt 或 prompt_template 的 OpenAI Agent。"""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        temperature: float = 0.2,
        verbose: bool = False,
        system_prompt: str | None = None,
        prompt_template: ChatPromptTemplate | None = None,
        json_schema: dict | None = None,
        json_max_retries: int = DEFAULT_JSON_RETRIES,
    ) -> None:
        """初始化 OpenAIAgent。

        参数说明（带示例）：
        - model: 模型名称。例如 "gpt-4o-mini"。
          说明：该参数可通过环境变量 OPENAI_MODEL 默认化。
        - base_url: OpenAI 兼容接口地址。例如 "https://api.gpt.ge/v1/"。
          说明：该参数可通过环境变量 OPENAI_BASE_URL 默认化。
        - temperature: 采样温度。例如 0.0（更稳）/ 0.7（更发散）。
        - verbose: 是否输出 Agent 执行细节日志。
        - system_prompt: 系统提示词（不传则使用默认）。
          注意：如果传入 prompt_template，则 system_prompt 不会再被注入，避免重复。
        - prompt_template: 完全自定义 Prompt 模板。例如：
          ChatPromptTemplate.from_messages([
              ("system", "你是严格的审稿助手。"),
              ("human", "{input}"),
              MessagesPlaceholder(variable_name="agent_scratchpad"),
          ])
        - json_schema: OpenAI 的 JSON Schema 约束（可选）。
          说明：传入后将使用 response_format=json_schema 强制结构化输出。
          示例：
          {
              "name": "my_schema",
              "schema": {
                  "type": "object",
                  "properties": {
                      "title": {"type": "string"},
                      "summary": {"type": "string"}
                  },
                  "required": ["title", "summary"],
                  "additionalProperties": False
              },
              "strict": True
          }
        - json_max_retries: JSON 解析失败时的重试次数（默认 1）。
        """
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is not set")

        # JSON 解析失败时的重试次数（仅用于 invoke_json）
        self._json_max_retries = json_max_retries

        # Langfuse 回调（若未配置则为空）
        callback = get_langchain_callback()
        callbacks = [callback] if callback else None

        # 构建模型参数（可选：response_format=json_schema）
        model_kwargs = None
        if json_schema is not None:
            model_kwargs = {
                "response_format": {"type": "json_schema", "json_schema": json_schema}
            }
            # 创建 OpenAI 兼容 ChatOpenAI 客户端
            llm = ChatOpenAI(
                model=model,
                api_key=api_key,
                base_url=base_url,
                temperature=temperature,
                model_kwargs=model_kwargs,
                callbacks=callbacks,
            )
        else:
            # 创建 OpenAI 兼容 ChatOpenAI 客户端
            llm = ChatOpenAI(
                model=model,
                api_key=api_key,
                base_url=base_url,
                temperature=temperature,
                callbacks=callbacks,
            )



        self._prompt_template = prompt_template

        # 如果传入了自定义模板，则默认不再注入 system_prompt
        if prompt_template is not None:
            graph_system_prompt = None
        else:
            graph_system_prompt = system_prompt or "You are a helpful assistant."

        # 使用 LangChain 1.2+ 的 graph agent
        self._graph = lc_create_agent(
            model=llm,
            tools=[],
            system_prompt=graph_system_prompt,
            debug=verbose,
        )

    def invoke(self, input_text: str) -> str:
        """调用 Agent 并返回输出文本。

        参数说明（带示例）：
        - input_text: 用户输入文本。例如 "请用一句话解释 LangChain 是什么？"
        """
        if self._prompt_template is None:
            messages = [{"role": "user", "content": input_text}]
        else:
            messages = self._prompt_template.format_messages(input=input_text)

        # 调用 graph，并取最后一条模型输出
        result: Dict[str, Any] = self._graph.invoke({"messages": messages})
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

        适用于 response_format=json_schema 的场景：
        - input_text: 用户输入文本
        - max_retries: 解析失败时的重试次数（默认读取配置）
        """
        """调用 Agent 并解析 JSON 输出（支持错误信息反馈重试）。

        适用于 response_format=json_schema 的场景：
        - input_text: 用户输入文本
        - schema: 期望的 Pydantic Schema（可选）。传入后自动解析为该对象
        - max_retries: 解析失败时的重试次数（默认读取配置）
        """
        retry_times = self._json_max_retries if max_retries is None else max_retries
        last_err: Exception | None = None
        last_output = ""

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
        raise RuntimeError("invoke_json_with_schema: unexpected error")
