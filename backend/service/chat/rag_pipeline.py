"""RAG 检索前的查询压缩与召回流水线。

职责：
- 对最新问题做查询重写（LLM / 关键词拼接）
- 生成检索向量并从领域知识库召回 TopK 文本

注意：本模块不直接调用大模型生成最终回答，仅负责“检索前处理”。
"""
from __future__ import annotations

import logging
import os
from typing import Any, Callable, Iterable, Sequence

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from backend.algorithm.query_rewrite_common import RewriteResult
from backend.algorithm.query_rewrite_keyword import rewrite_with_keyword
from backend.algorithm.query_rewrite_llm import rewrite_with_llm
from backend.service.common.embedding_provider import get_embedding
from backend.service.common.input_normalizer import SmartInputNormalizer
from backend.service.common.langchain_factory import build_chat_llm
from backend.service.common.langfuse_integration import build_langchain_invoke_config
from backend.service.storage.vector_service import search_domain_knowledge_docs, search_user_memory_docs

logger = logging.getLogger(__name__)


# 典型指代/省略短语（用于判断是否需要重写）
_PRONOUN_HINTS = (
    "它",
    "这个",
    "那",
    "那个",
    "怎么开通",
    "多少钱",
    "怎么申请",
)

# Few-shot 重写提示词（可按需扩展样例）
_REWRITE_SYSTEM_PROMPT = (
    "你是一个搜索查询优化器。请根据【历史对话】和【最新问题】将最新问题改写为"
    "一个独立且完整的查询语句，用于知识库检索。"
    "不要回答问题，仅输出查询短句。"
)

_REWRITE_FEWSHOT = """示例1\n历史：用户问“财务报销流程是什么？”，助手回答了流程。\n最新：那票据有什么要求？\n输出：财务报销对票据有什么要求？\n\n示例2\n历史：用户问“上海的天气如何？”，助手回答天气。\n最新：那北京呢？\n输出：北京的天气如何？\n"""


def _contains_pronoun(text: str) -> bool:
    """检测是否包含明显的指代/省略短语。"""
    for token in _PRONOUN_HINTS:
        if token in text:
            return True
    return False


def build_llm_rewriter_from_env(
    session_id: str | None = None,
    user_id: str | int | None = None,
) -> Callable[[str, str], str] | None:
    """根据环境变量构建 LLM 重写器。

    参数来源（环境变量）：
    - REWRITE_PROVIDER=deepseek/openai
    - DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / DEEPSEEK_REWRITE_MODEL
    - OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_REWRITE_MODEL
    """
    provider = os.getenv("REWRITE_PROVIDER", "").strip().lower()
    if provider == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = os.getenv("DEEPSEEK_BASE_URL", "").strip()
        model = os.getenv("DEEPSEEK_REWRITE_MODEL", "deepseek-chat").strip()
    else:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("OPENAI_REWRITE_MODEL", "gpt-4o-mini").strip()

    # 未配置 API Key，直接返回 None（上层会走关键词拼接）
    if not api_key:
        logger.info("rag_pipeline: LLM 重写器未启用（缺少 API Key）")
        return None

    logger.info("rag_pipeline: LLM 重写器启用 provider=%s model=%s", provider or "openai", model)
    llm = build_chat_llm(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.2,
        max_tokens=64,
        session_id=session_id,
        user_id=user_id,
    )
    if llm is None:
        return None

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", _REWRITE_SYSTEM_PROMPT),
            ("user", "{user_prompt}"),
        ]
    )
    chain = prompt | llm | StrOutputParser()

    def _rewriter(history_snapshot: str, norm_input: str) -> str:
        """调用轻量模型进行查询重写。"""
        # 将 few-shot 示例 + 历史 + 最新问题拼成可控 prompt
        user_prompt = (
            f"{_REWRITE_FEWSHOT}\n"
            f"历史记录：{history_snapshot}\n"
            f"最新问题：{norm_input}\n"
            "输出查询："
        )
        # Langfuse v3 需要使用 metadata.langfuse_session_id 才会落到顶层 session_id
        # 同时保留 session_id 作为业务侧调试字段。
        config = build_langchain_invoke_config(session_id=session_id, user_id=user_id)
        content = chain.invoke({"user_prompt": user_prompt}, config=config)
        return (content or "").strip()

    return _rewriter


def _build_history_snapshot(messages: Sequence[Any], limit: int = 2) -> list[str]:
    """从历史消息中构造压缩用的上下文快照。

    - 只保留最近 N 条
    - 统一格式："role: content"
    """
    if not messages:
        return []
    snapshot: list[str] = []
    for msg in messages[-limit:]:
        role = getattr(msg, "role", "")
        content = getattr(msg, "content", "")
        if role and content:
            snapshot.append(f"{role}: {content}")
    return snapshot


def _normalize_latest_input(messages: Sequence[Any], domain: str) -> str:
    """取最近一条用户消息并做归一化。"""
    if not messages:
        return ""
    latest_user = next(
        (msg for msg in reversed(messages) if getattr(msg, "role", "") == "user"),
        messages[-1],
    )
    normalizer = SmartInputNormalizer()
    return normalizer.normalize(getattr(latest_user, "content", ""), domain=domain)


def _should_rewrite(norm_input: str, s_inertia: float | None) -> bool:
    """判断是否需要触发查询压缩。

    触发条件：
    - 输入极短
    - 指代词命中
    - 语义惯性分高
    """
    if len(norm_input) <= 6:
        return True
    if _contains_pronoun(norm_input):
        return True
    if s_inertia is not None and s_inertia >= 0.6:
        return True
    return False


def _prefer_llm(norm_input: str, s_inertia: float | None) -> bool:
    """决定是否优先走 LLM 重写策略。"""
    if _contains_pronoun(norm_input):
        return True
    if s_inertia is not None and s_inertia >= 0.7:
        return True
    return False


def build_standalone_query(
    norm_input: str,
    history_snapshot: Iterable[str],
    domain_hint: str,
    s_inertia: float | None,
    rewriter: Callable[[str, str], str] | None = None,
) -> RewriteResult:
    """根据触发规则选择重写策略并生成 standalone_query 独立查询语句。

    - 有 rewriter 且优先条件成立 -> LLM 重写
    - 否则 -> 关键词拼接
    - 未触发 -> 直接返回原始输入
    """
    # 不触发压缩：直接返回原始输入
    if not _should_rewrite(norm_input, s_inertia):
        return RewriteResult(strategy="none", standalone_query=norm_input)

    # A计划  LLM重写
    # 优先走 LLM 重写（更准确，但成本更高）
    if rewriter is not None and _prefer_llm(norm_input, s_inertia):
        return rewrite_with_llm(norm_input, history_snapshot, rewriter)

    # B计划  拼接
    # 兜底：关键词拼接（低成本）
    return rewrite_with_keyword(norm_input, domain_hint)


def _build_structured_refs(
    docs: list[dict[str, Any]],
    source_tag: str,
) -> list[dict[str, Any]]:
    """将召回结果转换为结构化引用格式（带来源/置信度）。"""
    refs: list[dict[str, Any]] = []
    for idx, item in enumerate(docs, 1):
        payload = item.get("payload") or {}
        text = payload.get("text") or payload.get("content") or ""
        refs.append(
            {
                "id": payload.get("id") or payload.get("doc_id") or f"{source_tag}-{idx}",
                "source": payload.get("source") or source_tag,
                "title": payload.get("title") or payload.get("name") or "",
                "score": item.get("score"),
                "text": text,
            }
        )
    return refs


def _format_structured_refs(refs: list[dict[str, Any]]) -> str:
    """将结构化引用转换为可读文本片段。"""
    if not refs:
        return ""
    lines: list[str] = []
    for idx, ref in enumerate(refs, 1):
        score = ref.get("score")
        score_text = f"{float(score):.3f}" if score is not None else "NA"
        source = ref.get("source") or "unknown"
        title = ref.get("title") or ""
        header = f"[{idx}] 置信度:{score_text} 来源:{source}"
        if title:
            header += f" 标题:{title}"
        lines.append(header)
        lines.append(f"内容: {ref.get('text') or ''}")
    return "\n".join(lines)


def retrieve_rag_context(
    domain_id: str,
    user_id: int,
    messages: Sequence[Any],
    current_vector: Sequence[float] | None,
    domain_hint: str,
    s_inertia: float | None = None,
    rewriter: Callable[[str, str], str] | None = None,
    session_id: str | None = None,
    top_k: int = 3,
) -> tuple[RewriteResult, list[dict[str, Any]], list[dict[str, Any]]]:
    """执行“查询压缩 + 向量检索”完整链路。

    返回：
    - RewriteResult: standalone_query 与策略
    - domain_refs: 领域知识结构化引用（带来源/置信度）
    - memory_refs: 长期记忆结构化引用（带来源/置信度）
    """
    logger.info(
        "rag_pipeline: start domain_id=%s user_id=%s s_inertia=%s",
        domain_id,
        user_id,
        s_inertia,
    )
    # 取最新用户输入并归一化
    norm_input = _normalize_latest_input(messages, domain=domain_id)
    if not norm_input:
        logger.warning("rag_pipeline: norm_input 为空，跳过检索")
        return RewriteResult(strategy="none", standalone_query=""), [], []

    # 构造最小历史上下文，用于重写器理解指代
    history_snapshot = _build_history_snapshot(messages)
    rewrite_result = build_standalone_query(
        norm_input=norm_input,
        history_snapshot=history_snapshot,
        domain_hint=domain_hint,
        s_inertia=s_inertia,
        rewriter=rewriter,
    )

    # 如果 rewrite 没有改变输入且已有 current_vector，可直接复用
    standalone_query = rewrite_result.standalone_query or norm_input
    logger.info(
        "rag_pipeline: rewrite strategy=%s query_changed=%s input_len=%d query_len=%d",
        rewrite_result.strategy,
        standalone_query != norm_input,
        len(norm_input),
        len(standalone_query),
    )
    if standalone_query == norm_input and current_vector:
        query_vector = list(current_vector)
        logger.info("rag_pipeline: 复用 current_vector 进行检索")
    else:
        try:
            query_vector = get_embedding(standalone_query, session_id=session_id)
            logger.info("rag_pipeline: 重新向量化 standalone_query 完成")
        except Exception:
            # 向量化失败时降级到 current_vector（可能为空）
            query_vector = list(current_vector or [])
            logger.warning("rag_pipeline: 向量化失败，降级使用 current_vector")

    if not query_vector:
        logger.warning("rag_pipeline: query_vector 为空，跳过检索")
        return rewrite_result, [], []

    # 领域知识检索（权威知识库）
    domain_docs = search_domain_knowledge_docs(query_vector, domain_id, limit=top_k)
    # 长期记忆检索（强制 domain_id + user_id 过滤）
    memory_docs = search_user_memory_docs(query_vector, domain_id, user_id, limit=2)
    logger.info(
        "rag_pipeline: retrieved domain_docs=%d memory_docs=%d",
        len(domain_docs),
        len(memory_docs),
    )
    domain_refs = _build_structured_refs(domain_docs, "domain_knowledge")
    memory_refs = _build_structured_refs(memory_docs, "long_memory")
    return rewrite_result, domain_refs, memory_refs
