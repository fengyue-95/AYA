"""Tool output summarizer for oversized third-party responses.

目标：
- 仅对配置命中的工具方法做总结；
- 仅在输出超过阈值时触发 LLM 总结；
- 支持 `.env` 直接配置与 JSON 文件配置两种方式。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.service.common.langchain_factory import build_default_chat_llm
from backend.service.common.langfuse_integration import build_langchain_invoke_config


def _env_bool(name: str, default: bool) -> bool:
    raw = str(os.getenv(name, "")).strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _env_int(name: str, default: int, minimum: int) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return max(minimum, default)
    try:
        value = int(raw)
    except Exception:
        return max(minimum, default)
    return max(minimum, value)


def _normalize_method_name(name: str | None) -> str:
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    return raw.replace("_", "-")


def _extract_message_content(message: Any) -> str:
    """从模型返回对象里提取文本。"""
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, dict) and "text" in part:
                chunks.append(str(part["text"]))
            elif isinstance(part, str):
                chunks.append(part)
        return "\n".join(chunks).strip()
    return str(content or "").strip()


class _SafeFormatDict(dict[str, str]):
    """format_map 兜底：缺失变量不抛错，保留原占位符。"""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


@dataclass(frozen=True)
class SummaryRule:
    method: str
    prompt: str


def _parse_rules_payload(payload: Any) -> dict[str, str]:
    """将对象/数组两类 JSON 结构解析成 method->prompt。"""
    out: dict[str, str] = {}
    if isinstance(payload, dict):
        for key, value in payload.items():
            method = _normalize_method_name(str(key or ""))
            prompt = str(value or "").strip()
            if method and prompt:
                out[method] = prompt
        return out
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            method = _normalize_method_name(str(item.get("method") or item.get("tool") or ""))
            prompt = str(item.get("prompt") or "").strip()
            if method and prompt:
                out[method] = prompt
    return out


def _load_rules_from_file(path_text: str) -> dict[str, str]:
    path = Path(path_text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.exists() or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return _parse_rules_payload(payload)


def _load_rules_from_env_json() -> dict[str, str]:
    raw = str(os.getenv("MANUS_TOOL_SUMMARY_RULES_JSON", "")).strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        return {}
    return _parse_rules_payload(payload)


def _load_rules_from_env_pairs() -> dict[str, str]:
    """从 pair 配置读取规则。

    约定：
    - MANUS_TOOL_SUMMARY_METHODS: 逗号分隔的方法名列表
    - MANUS_TOOL_SUMMARY_PROMPTS: 使用 `||` 分隔的提示词列表
    """
    methods_raw = str(os.getenv("MANUS_TOOL_SUMMARY_METHODS", "")).strip()
    prompts_raw = str(os.getenv("MANUS_TOOL_SUMMARY_PROMPTS", "")).strip()
    if not methods_raw or not prompts_raw:
        return {}
    methods = [_normalize_method_name(item) for item in methods_raw.split(",")]
    methods = [item for item in methods if item]
    prompts = [str(item or "").strip() for item in prompts_raw.split("||")]
    if not methods or not prompts:
        return {}
    pairs_count = min(len(methods), len(prompts))
    out: dict[str, str] = {}
    for index in range(pairs_count):
        method = methods[index]
        prompt = prompts[index]
        if method and prompt:
            out[method] = prompt
    return out


def load_tool_summary_rules() -> dict[str, str]:
    """加载工具总结规则。

    优先级（后者覆盖前者）：
    1) 配置文件 `MANUS_TOOL_SUMMARY_CONFIG_PATH`
    2) `MANUS_TOOL_SUMMARY_RULES_JSON`
    3) `MANUS_TOOL_SUMMARY_METHODS` + `MANUS_TOOL_SUMMARY_PROMPTS`
    """
    rules: dict[str, str] = {}
    config_path = str(os.getenv("MANUS_TOOL_SUMMARY_CONFIG_PATH", "")).strip()
    if config_path:
        rules.update(_load_rules_from_file(config_path))
    rules.update(_load_rules_from_env_json())
    rules.update(_load_rules_from_env_pairs())
    return rules


class ToolOutputSummarizer:
    """按方法名配置的工具输出总结器。"""

    def __init__(self, session_id: str | None = None) -> None:
        self._session_id = session_id

    def _invoke_llm(self, llm: Any, prompt: str) -> Any:
        """调用 llm.invoke，并注入统一 session metadata。"""
        invoke_config = build_langchain_invoke_config(session_id=self._session_id)
        if invoke_config is None:
            return llm.invoke(prompt)
        try:
            return llm.invoke(prompt, config=invoke_config)
        except TypeError:
            # 兼容不支持 config 形参的测试桩/旧对象
            return llm.invoke(prompt)

    def summarize_if_needed(
        self,
        *,
        tool_name: str,
        instruction: str,
        raw_output: str,
    ) -> tuple[str, dict[str, Any]]:
        """在满足条件时执行总结，否则返回原始输出。"""
        text = str(raw_output or "").strip()
        normalized_tool = _normalize_method_name(tool_name)
        metadata: dict[str, Any] = {
            "tool_output_summary_enabled": False,
            "tool_output_summary_applied": False,
            "tool_output_summary_tool": normalized_tool,
            "tool_output_original_chars": len(text),
        }
        if not text:
            return text, metadata

        enabled = _env_bool("MANUS_TOOL_SUMMARY_ENABLED", True)
        metadata["tool_output_summary_enabled"] = enabled
        if not enabled:
            return text, metadata

        rules = load_tool_summary_rules()
        prompt_template = str(rules.get(normalized_tool) or "").strip()
        if not prompt_template:
            metadata["tool_output_summary_reason"] = "tool_not_configured"
            return text, metadata

        trigger_chars = _env_int("MANUS_TOOL_SUMMARY_TRIGGER_CHARS", 6000, 1)
        metadata["tool_output_summary_trigger_chars"] = trigger_chars
        if len(text) < trigger_chars:
            metadata["tool_output_summary_reason"] = "below_threshold"
            return text, metadata

        llm = build_default_chat_llm(session_id=self._session_id)
        if llm is None:
            metadata["tool_output_summary_reason"] = "llm_unavailable"
            return text, metadata

        max_input_chars = _env_int("MANUS_TOOL_SUMMARY_MAX_INPUT_CHARS", 12000, 80)
        source_text = text[:max_input_chars]
        prompt = prompt_template.format_map(
            _SafeFormatDict(
                {
                    "tool_name": normalized_tool,
                    "instruction": str(instruction or "").strip(),
                    "raw_output": source_text,
                }
            )
        )
        try:
            message = self._invoke_llm(llm, prompt)
            summarized = _extract_message_content(message)
        except Exception as exc:
            metadata["tool_output_summary_reason"] = "invoke_failed"
            metadata["tool_output_summary_error"] = str(exc)
            return text, metadata

        if not summarized:
            metadata["tool_output_summary_reason"] = "empty_summary"
            return text, metadata

        metadata["tool_output_summary_applied"] = True
        metadata["tool_output_summary_reason"] = "applied"
        metadata["tool_output_summary_chars"] = len(summarized)
        return summarized, metadata
