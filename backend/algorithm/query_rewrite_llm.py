"""LLM 驱动的查询重写策略（准确率高、成本高）。"""
from __future__ import annotations

from typing import Callable, Iterable

from backend.algorithm.query_rewrite_common import (
    RewriteResult,
    _build_history_snapshot,
    _call_rewriter,
    _normalize_text,
)


def rewrite_with_llm(
    norm_input: str,
    history: Iterable[str],
    rewriter: Callable[[str, str], str],
) -> RewriteResult:
    """使用注入式 LLM 重写器将碎片化问题改写为独立查询。

    约束：
    - 不允许回答问题，只能输出检索用查询
    - 输出必须是一个简洁短句
    - 若重写失败/空字符串，回退到原始输入
    """
    # 输入归一化
    query = _normalize_text(norm_input)
    # 构建历史快照（最近几轮对话串）
    history_snapshot = _build_history_snapshot(history)
    # 调用外部重写器（可是真实 LLM，也可在测试中注入 stub）
    rewritten = _call_rewriter(rewriter, history_snapshot, query)

    # 空结果兜底：直接用原始输入
    standalone = rewritten or query
    return RewriteResult(strategy="llm", standalone_query=standalone)
