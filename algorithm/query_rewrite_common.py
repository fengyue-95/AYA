"""查询重写（Query Rewriting）公共类型与工具方法。

该模块不依赖外部服务，只提供通用的数据结构与文本处理工具，
用于在不同重写策略之间共享逻辑与约定。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Optional


@dataclass(frozen=True)
class RewriteResult:
    """查询重写结果。

    - strategy: 重写策略标识（none | keyword | llm）
    - standalone_query: 最终可用于检索的“独立查询语句”
    """

    strategy: str
    standalone_query: str


def _normalize_text(text: str) -> str:
    """统一裁剪空白，避免空字符串/None干扰后续逻辑。"""
    return (text or "").strip()


def _build_history_snapshot(history: Iterable[str]) -> str:
    """将历史对话序列拼成可读的上下文快照。"""
    items = [item.strip() for item in history if item and item.strip()]
    return "\n".join(items)


def _call_rewriter(
    rewriter: Callable[[str, str], str],
    history_snapshot: str,
    norm_input: str,
) -> str:
    """调用外部重写器（如 LLM），并确保输出归一化。"""
    return _normalize_text(rewriter(history_snapshot, norm_input))
