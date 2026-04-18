"""关键词拼接的查询重写策略（零成本、最快）。"""
from __future__ import annotations

from backend.algorithm.query_rewrite_common import RewriteResult, _normalize_text


def rewrite_with_keyword(norm_input: str, domain_hint: str) -> RewriteResult:
    """将领域关键词强行拼接到用户输入前面。

    逻辑：
    - 如果两者都存在：standalone = "{domain_hint} {norm_input}"
    - 如果一方为空：直接返回另一方

    该策略不保证语句自然，但对向量检索非常友好。
    """
    # 归一化，避免空格/None 造成拼接脏数据
    hint = _normalize_text(domain_hint)
    query = _normalize_text(norm_input)

    if hint and query:
        standalone = f"{hint} {query}".strip()
    else:
        standalone = hint or query

    return RewriteResult(strategy="keyword", standalone_query=standalone)
