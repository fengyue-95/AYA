"""最终回答生成（LLM 调用）。

说明：
- 将 system_prompt + user_prompt 直接提交给模型
- 只负责生成，不负责重写/检索
"""
from __future__ import annotations

import os
from typing import Any, Tuple

from service.common.langfuse_integration import build_langfuse_kwargs, get_openai_client_class


def _build_chat_client_from_env() -> Tuple[Any, str, float, int | None] | None:
    """从环境变量构建 LLM 客户端。

    支持：
    - CHAT_PROVIDER=openai/qwen
    - OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL
    - QWEN_API_KEY / QWEN_BASE_URL / QWEN_CHAT_MODEL (或 QWEN_MODEL)
    - CHAT_TEMPERATURE / CHAT_MAX_TOKENS
    """
    # 选择模型提供方（默认 OpenAI 兼容接口）
    provider = os.getenv("CHAT_PROVIDER", "openai").strip().lower()
    # 采样温度（越低越稳）
    temperature = float(os.getenv("CHAT_TEMPERATURE", "0.2"))
    # 最大输出长度（不配置则交给模型默认）
    max_tokens_env = os.getenv("CHAT_MAX_TOKENS", "").strip()
    max_tokens = int(max_tokens_env) if max_tokens_env else None

    if provider == "qwen":
        # Qwen 配置
        api_key = os.getenv("QWEN_API_KEY", "").strip()
        base_url = os.getenv("QWEN_BASE_URL", "").strip() or None
        model = os.getenv("QWEN_CHAT_MODEL", "").strip() or os.getenv(
            "QWEN_MODEL", "qwen-turbo"
        )
    else:
        # OpenAI / OpenAI 兼容接口配置
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("CHAT_MODEL", "").strip() or os.getenv(
            "OPENAI_MODEL", "gpt-4o-mini"
        )

    # 未配置 API Key 时直接返回 None（上层会返回空响应）
    if not api_key:
        return None

    openai_client_cls = get_openai_client_class()
    client = openai_client_cls(api_key=api_key, base_url=base_url)
    return client, model, temperature, max_tokens


def generate_answer(system_prompt: str, user_prompt: str, session_id: str | None = None) -> str:
    """调用 LLM 生成最终回答。

    若未配置 API Key，则返回空字符串。
    """
    config = _build_chat_client_from_env()
    if config is None:
        return ""

    client, model, temperature, max_tokens = config
    # 直接提交 system + user 两段 prompt
    langfuse_kwargs = build_langfuse_kwargs(client, session_id)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=temperature,
        max_tokens=max_tokens,
        **langfuse_kwargs,
    )
    content = resp.choices[0].message.content or ""
    return content.strip()
