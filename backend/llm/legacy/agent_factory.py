"""LLM Agent 工厂（可插拔、可替换）。

设计目标：
- 统一入口创建不同 LLM Agent
- 支持运行时注册新 Provider
- 默认内置 OpenAI / DeepSeek / Qwen 等实现
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable

ProviderBuilder = Callable[..., Any]


class AgentFactory:
    """LLM Agent 工厂类（静态注册表）。"""

    _registry: Dict[str, ProviderBuilder] = {}

    @classmethod
    def register(cls, name: str, builder: ProviderBuilder, *, overwrite: bool = False) -> None:
        """注册一个新的 Provider。

        参数说明：
        - name: Provider 名称，例如 "openai" / "deepseek" / "qwen"
        - builder: 返回 Agent 实例的函数
        - overwrite: 是否允许覆盖已有 Provider
        """
        key = name.strip().lower()
        if not overwrite and key in cls._registry:
            raise ValueError(f"Provider already registered: {key}")
        cls._registry[key] = builder

    @classmethod
    def unregister(cls, name: str) -> None:
        """移除 Provider（若不存在则忽略）。"""
        key = name.strip().lower()
        cls._registry.pop(key, None)

    @classmethod
    def supported(cls) -> Iterable[str]:
        """返回当前支持的 Provider 名称列表。"""
        return sorted(cls._registry.keys())

    @classmethod
    def create(cls, name: str, **kwargs: Any) -> Any:
        """创建指定 Provider 的 Agent 实例。

        示例：
        - AgentFactory.create("openai", model="gpt-4o-mini")
        - AgentFactory.create("deepseek", system_prompt="...")
        """
        key = name.strip().lower()
        if key not in cls._registry:
            raise ValueError(f"Unknown provider: {key}. Supported: {', '.join(cls.supported())}")
        return cls._registry[key](**kwargs)

    @classmethod
    def create_default(cls, **kwargs: Any) -> Any:
        """创建默认 Provider 的 Agent（读取环境变量 LLM_PROVIDER）。"""
        provider = os.getenv("LLM_PROVIDER", "openai")
        return cls.create(provider, **kwargs)


def _register_builtin_providers() -> None:
    """注册内置 Provider（惰性导入，避免不必要的依赖加载）。"""

    def _openai_builder(**kwargs: Any) -> Any:
        from backend.llm.legacy.openai_agent import OpenAIAgent

        return OpenAIAgent(**kwargs)

    def _openai_tools_builder(**kwargs: Any) -> Any:
        from backend.llm.legacy.openai_agent_tools import OpenAIToolsAgent

        return OpenAIToolsAgent(**kwargs)

    def _deepseek_builder(**kwargs: Any) -> Any:
        from backend.llm.legacy.deepseek_agent import DeepSeekAgent

        return DeepSeekAgent(**kwargs)

    def _deepseek_tools_builder(**kwargs: Any) -> Any:
        from backend.llm.legacy.deepseek_agent_tools import DeepSeekToolsAgent

        return DeepSeekToolsAgent(**kwargs)

    def _qwen_builder(**kwargs: Any) -> Any:
        from backend.llm.qwen_agent import QwenOmniAgent

        return QwenOmniAgent(**kwargs)

    AgentFactory.register("openai", _openai_builder, overwrite=True)
    AgentFactory.register("openai_tools", _openai_tools_builder, overwrite=True)
    AgentFactory.register("deepseek", _deepseek_builder, overwrite=True)
    AgentFactory.register("deepseek_tools", _deepseek_tools_builder, overwrite=True)
    AgentFactory.register("qwen", _qwen_builder, overwrite=True)


_register_builtin_providers()

__all__ = ["AgentFactory"]
