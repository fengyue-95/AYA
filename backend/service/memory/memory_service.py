"""统一记忆服务入口（MemoryService）。

设计定位：
1) 对外只暴露统一记忆操作（add/search/summary/forget/consolidate）；
2) 业务层不直接感知 Redis/MySQL/Mongo/Vector 细节；
3) 在本服务内部完成“按意图分发到具体存储”的编排。

当前阶段（第一步）范围：
- 已完成：统一接口 + 存储分发骨架 + 基础错误隔离；
- 未完成：全量业务切换、细粒度忘记策略、周期性压缩与离线归档任务。

涉及存储服务（均来自 service.storage）：
- Redis 会话短期历史：append_history_message
  - Key: agent:session:{session_id}:history
  - Value: {"role","content"}
- MySQL 会话消息：create_chat_message / list_chat_messages_by_session / soft_delete_session
  - 表：chat_messages / chat_sessions
- Mongo 任务步骤快照：get_latest_task_step_run_doc / get_task_step_rows
  - 集合：task_steps
- Vector 长期记忆：search_domain_knowledge_docs / search_user_memory_docs / upsert_user_memory_doc
  - 集合：Qdrant domain_knowledge / memory（由环境变量控制）
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from backend.service.storage.mongo_task_step_service import (
    get_latest_task_step_run_doc,
    get_task_step_rows,
)
from backend.service.storage.mysql_chat_service import (
    create_chat_message,
    list_chat_messages_by_session,
    soft_delete_session,
)
from backend.service.storage.redis_session_service import append_history_message
from backend.service.storage.vector_service import (
    search_domain_knowledge_docs,
    search_user_memory_docs,
    upsert_user_memory_doc,
)

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class MemoryAddInput:
    """统一记忆写入入参。

    字段说明：
    - write_redis_history: 是否写 Redis 会话短期记忆（默认开）
    - write_mysql_message: 是否同步写 MySQL chat_messages（默认关）
    - write_vector_memory: 是否同步写向量长期记忆（默认关）
    - vector/vector_payload: 仅 write_vector_memory=True 时生效
    """

    # 会话 ID（Redis/MySQL/Mongo 统一主线字段）
    session_id: str
    # 用户 ID（向量记忆写入时必填）
    user_id: int | None
    # 消息角色：user/assistant/system
    role: str
    # 消息正文（短期历史与消息落库的主内容）
    content: str
    # 领域 ID（写向量记忆时必填，用于 domain 过滤）
    domain_id: str | None = None
    # 任务 ID / run_id（用于消息与任务过程关联）
    task_id: str | None = None
    # MySQL chat_messages.extra_info 扩展字段
    extra_info: dict[str, Any] | None = None
    # 记忆向量（write_vector_memory=True 时必填）
    vector: Sequence[float] | None = None
    # 向量 payload 扩展字段（会自动补 text/session_id/source 等）
    vector_payload: dict[str, Any] | None = None
    # 是否写 Redis 会话短期历史
    write_redis_history: bool = True
    # 是否写 MySQL chat_messages
    write_mysql_message: bool = False
    # 是否写 Qdrant 用户长期记忆
    write_vector_memory: bool = False
    # Redis history 最大窗口长度（LPUSH + LTRIM）
    redis_max_len: int = 10
    # Redis history TTL（秒），None 表示不额外设置
    redis_ttl_seconds: int | None = None
    # Redis history 是否做“相邻重复”去重
    redis_dedupe_consecutive: bool = False


@dataclass
class MemoryAddResult:
    """统一记忆写入结果。"""

    # 本次 add 是否整体成功（errors 为空即 True）
    success: bool
    # 各存储写入次数统计，如 redis_history/vector_user_memory
    writes: dict[str, int] = field(default_factory=dict)
    # 分存储错误列表，格式："{store}:{error}"
    errors: list[str] = field(default_factory=list)


@dataclass
class MemorySearchInput:
    """统一记忆检索入参。

    检索源开关：
    - include_session_messages: MySQL 会话历史
    - include_task_snapshot: Mongo 任务步骤快照
    - include_domain_knowledge: Qdrant 领域知识库
    - include_user_memory: Qdrant 用户长期记忆库
    """

    # 会话 ID（用于会话消息与任务快照检索）
    session_id: str | None = None
    # 用户 ID（用于用户长期记忆检索）
    user_id: int | None = None
    # 领域 ID（用于向量检索过滤）
    domain_id: str | None = None
    # 查询向量（向量检索源开启时需要）
    query_vector: Sequence[float] | None = None
    # 是否检索 MySQL 会话历史
    include_session_messages: bool = True
    # 是否检索 Mongo 任务步骤快照
    include_task_snapshot: bool = True
    # 是否检索 Qdrant 领域知识
    include_domain_knowledge: bool = True
    # 是否检索 Qdrant 用户长期记忆
    include_user_memory: bool = True
    # 会话消息检索条数上限
    session_message_limit: int = 20
    # 领域知识检索条数上限
    domain_knowledge_limit: int = 3
    # 用户长期记忆检索条数上限
    user_memory_limit: int = 2
    # 聚合后的总返回上限
    limit: int = 30


@dataclass
class MemorySearchItem:
    """统一记忆检索结果项。"""

    # 来源标识：vector_domain_knowledge/vector_user_memory/mysql_session_message/mongo_task_step
    source: str
    # 相关性分数（向量结果有值，结构化结果通常为 None）
    score: float | None
    # 标准化后的结果体（上层按 source 解释字段）
    payload: dict[str, Any]


@dataclass
class MemorySearchResult:
    """统一记忆检索结果。"""

    # 聚合后的结果列表（已排序并截断）
    items: list[MemorySearchItem] = field(default_factory=list)
    # 分来源错误列表，格式："{source}:{error}"
    errors: list[str] = field(default_factory=list)


@dataclass
class MemorySummaryInput:
    """统一记忆摘要入参。"""

    # 会话 ID（用于拉取会话消息 + 任务快照）
    session_id: str | None = None
    # 用户 ID（用于用户长期记忆）
    user_id: int | None = None
    # 领域 ID（用于领域知识/长期记忆过滤）
    domain_id: str | None = None
    # 查询向量（用于向量源召回）
    query_vector: Sequence[float] | None = None
    # 摘要最大行数（输出压缩长度控制）
    max_lines: int = 6


@dataclass
class MemorySummaryResult:
    """统一记忆摘要结果。"""

    # 汇总后的摘要文本（可直接注入提示词）
    text: str
    # 参与汇总的证据条数（检索结果条目数）
    evidence_count: int
    # 汇总阶段产生的错误
    errors: list[str] = field(default_factory=list)


@dataclass
class MemoryForgetInput:
    """统一记忆遗忘入参（第一步仅提供最小实现）。

    当前仅支持：
    - hard_delete_session=True 时，转发到 MySQL 软删除会话（chat_sessions.status=0）
      并删除该会话消息（沿用现有 DAO 行为）。
    """

    # 会话 ID（会话删除必填）
    session_id: str | None = None
    # 用户 ID（会话删除必填，用于权限约束）
    user_id: int | None = None
    # 是否执行会话删除（第一步仅实现该路径）
    hard_delete_session: bool = False


@dataclass
class MemoryForgetResult:
    """统一记忆遗忘结果。"""

    # forget 操作是否成功（errors 为空即 True）
    success: bool
    # 删除计数明细，如 mysql_chat_session:1
    deleted: dict[str, int] = field(default_factory=dict)
    # forget 阶段错误信息
    errors: list[str] = field(default_factory=list)


@dataclass
class MemoryConsolidateInput:
    """统一记忆归档入参。"""

    # 会话 ID（沉淀来源会话）
    session_id: str
    # 用户 ID（写用户长期记忆时必填）
    user_id: int | None
    # 领域 ID（写向量长期记忆时必填）
    domain_id: str | None = None
    # 沉淀向量（写向量长期记忆时必填）
    vector: Sequence[float] | None = None
    # 已有总结文本；为空则自动走 summary() 生成
    text: str | None = None
    # 来源 run_id（用于追溯继承链）
    source_run_id: str | None = None
    # 向量 payload 扩展字段
    payload: dict[str, Any] | None = None
    # 是否写入长期向量记忆
    write_vector_memory: bool = True


@dataclass
class MemoryConsolidateResult:
    """统一记忆归档结果。"""

    # consolidate 是否成功（errors 为空即 True）
    success: bool
    # 最终沉淀文本（直接入库/可用于诊断）
    consolidated_text: str
    # 写入次数统计
    writes: dict[str, int] = field(default_factory=dict)
    # consolidate 阶段错误列表
    errors: list[str] = field(default_factory=list)


class MemoryService:
    """统一记忆服务。

    对外仅暴露：
    - add：写入原子记忆
    - search：统一检索
    - summary：生成简要摘要
    - forget：遗忘/删除
    - consolidate：沉淀记忆
    """

    def add(self, input_data: MemoryAddInput) -> MemoryAddResult:
        """写入原子记忆，并按开关分发到不同存储。

        典型调用入口（后续接入）：
        - 聊天开始/结束写消息
        - 工具执行产物沉淀
        - 任务暂停点的阶段性写入

        返回约定：
        - writes: 各存储成功写入次数
        - errors: 分存储错误列表，单点失败不阻断其它存储
        """
        writes: dict[str, int] = {}
        errors: list[str] = []

        if input_data.write_redis_history:
            try:
                # 短期记忆轨道：会话窗口消息，供 prompt 拼接与会话回显。
                append_history_message(
                    session_id=input_data.session_id,
                    role=input_data.role,
                    content=input_data.content,
                    max_len=max(1, int(input_data.redis_max_len)),
                    ttl_seconds=input_data.redis_ttl_seconds,
                    dedupe_consecutive=bool(input_data.redis_dedupe_consecutive),
                )
                writes["redis_history"] = writes.get("redis_history", 0) + 1
            except Exception as exc:
                logger.warning("memory.add redis history failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"redis_history:{exc}")

        if input_data.write_mysql_message:
            try:
                # 结构化消息落库：用于历史查询、审计和跨端回放。
                create_chat_message(
                    session_id=input_data.session_id,
                    role=input_data.role,
                    content=input_data.content,
                    domain_id=input_data.domain_id,
                    extra_info=input_data.extra_info,
                    task_id=input_data.task_id,
                )
                writes["mysql_chat_messages"] = writes.get("mysql_chat_messages", 0) + 1
            except Exception as exc:
                logger.warning("memory.add mysql message failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"mysql_chat_messages:{exc}")

        if input_data.write_vector_memory:
            try:
                # 向量长期记忆写入前做强约束校验，避免脏点写入。
                if input_data.user_id is None:
                    raise ValueError("user_id is required for vector memory upsert")
                if not input_data.domain_id:
                    raise ValueError("domain_id is required for vector memory upsert")
                if not input_data.vector:
                    raise ValueError("vector is required for vector memory upsert")

                # 统一补齐基础 payload 字段，减少上层重复拼装。
                payload = dict(input_data.vector_payload or {})
                payload.setdefault("text", input_data.content)
                payload.setdefault("role", input_data.role)
                payload.setdefault("session_id", input_data.session_id)
                payload.setdefault("source", "memory.add")
                payload.setdefault("created_at", _utc_now_iso())
                if input_data.task_id:
                    payload.setdefault("task_id", input_data.task_id)
                upsert_user_memory_doc(
                    vector=input_data.vector,
                    domain_id=input_data.domain_id,
                    user_id=int(input_data.user_id),
                    payload=payload,
                )
                writes["vector_user_memory"] = writes.get("vector_user_memory", 0) + 1
            except Exception as exc:
                logger.warning("memory.add vector upsert failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"vector_user_memory:{exc}")

        return MemoryAddResult(success=not errors, writes=writes, errors=errors)

    def search(self, input_data: MemorySearchInput) -> MemorySearchResult:
        """统一记忆检索（多源聚合）。

        聚合顺序：
        1) 向量召回（领域知识/用户长期记忆）
        2) MySQL 会话历史
        3) Mongo 任务快照

        排序策略：
        - 先按 score 的向量结果降序；
        - 无 score 的结构化结果按采集顺序追加；
        - 最后按 limit 截断。
        """
        items: list[MemorySearchItem] = []
        errors: list[str] = []

        if (
            input_data.include_domain_knowledge
            and input_data.query_vector
            and input_data.domain_id
        ):
            try:
                # 领域知识：按 domain_id 过滤检索，避免跨域污染。
                docs = search_domain_knowledge_docs(
                    vector=input_data.query_vector,
                    domain_id=input_data.domain_id,
                    limit=max(1, int(input_data.domain_knowledge_limit)),
                )
                for row in docs:
                    score_raw = row.get("score")
                    score = float(score_raw) if score_raw is not None else None
                    items.append(
                        MemorySearchItem(
                            source="vector_domain_knowledge",
                            score=score,
                            payload=dict(row.get("payload") or {}),
                        )
                    )
            except Exception as exc:
                logger.warning("memory.search domain knowledge failed: domain_id=%s err=%s", input_data.domain_id, exc)
                errors.append(f"vector_domain_knowledge:{exc}")

        if (
            input_data.include_user_memory
            and input_data.query_vector
            and input_data.domain_id
            and input_data.user_id is not None
        ):
            try:
                # 用户长期记忆：按 domain_id + user_id 双过滤。
                docs = search_user_memory_docs(
                    vector=input_data.query_vector,
                    domain_id=input_data.domain_id,
                    user_id=int(input_data.user_id),
                    limit=max(1, int(input_data.user_memory_limit)),
                )
                for row in docs:
                    score_raw = row.get("score")
                    score = float(score_raw) if score_raw is not None else None
                    items.append(
                        MemorySearchItem(
                            source="vector_user_memory",
                            score=score,
                            payload=dict(row.get("payload") or {}),
                        )
                    )
            except Exception as exc:
                logger.warning("memory.search user memory failed: user_id=%s err=%s", input_data.user_id, exc)
                errors.append(f"vector_user_memory:{exc}")

        if input_data.include_session_messages and input_data.session_id:
            try:
                # 会话短期/中期消息：MySQL 历史按时间正序返回。
                rows = list_chat_messages_by_session(
                    session_id=input_data.session_id,
                    limit=max(1, int(input_data.session_message_limit)),
                )
                for row in rows:
                    payload: dict[str, Any] = {
                        "role": str(getattr(row, "role", "") or ""),
                        "content": str(getattr(row, "content", "") or ""),
                        "task_id": str(getattr(row, "task_id", "") or ""),
                        "extra_info": (
                            getattr(row, "extra_info", None)
                            if isinstance(getattr(row, "extra_info", None), dict)
                            else {}
                        ),
                        "created_at": (
                            getattr(row, "created_at", None).isoformat()
                            if getattr(row, "created_at", None) is not None
                            else ""
                        ),
                    }
                    items.append(
                        MemorySearchItem(
                            source="mysql_session_message",
                            score=None,
                            payload=payload,
                        )
                    )
            except Exception as exc:
                logger.warning("memory.search session messages failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"mysql_session_message:{exc}")

        if input_data.include_task_snapshot and input_data.session_id:
            try:
                # 任务过程记忆：读取最新 task_id 的步骤快照，补充执行上下文。
                latest_doc = get_latest_task_step_run_doc(input_data.session_id)
                if latest_doc:
                    task_id = str((latest_doc or {}).get("task_id") or "").strip()
                    if task_id:
                        step_rows = get_task_step_rows(input_data.session_id, task_id)
                        for step in step_rows:
                            payload = {
                                "task_id": task_id,
                                "run_status": str((latest_doc or {}).get("run_status") or ""),
                                "base_goal": str((latest_doc or {}).get("base_goal") or ""),
                                "step_id": str((step or {}).get("step_id") or ""),
                                "objective": str((step or {}).get("objective") or ""),
                                "task_status": str((step or {}).get("task_status") or ""),
                                "result_summary": str((step or {}).get("result_summary") or ""),
                                "last_error": str((step or {}).get("last_error") or ""),
                            }
                            items.append(
                                MemorySearchItem(
                                    source="mongo_task_step",
                                    score=None,
                                    payload=payload,
                                )
                            )
            except Exception as exc:
                logger.warning("memory.search task snapshot failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"mongo_task_step:{exc}")

        # 统一排序策略：先按向量分值降序，其余记录保持原顺序追加。
        scored = [item for item in items if item.score is not None]
        unscored = [item for item in items if item.score is None]
        scored.sort(key=lambda x: float(x.score or 0.0), reverse=True)
        merged = scored + unscored
        capped = merged[: max(1, int(input_data.limit))]
        return MemorySearchResult(items=capped, errors=errors)

    def summary(self, input_data: MemorySummaryInput) -> MemorySummaryResult:
        """将多源记忆压缩成可注入提示词的文本摘要。"""
        search_result = self.search(
            MemorySearchInput(
                session_id=input_data.session_id,
                user_id=input_data.user_id,
                domain_id=input_data.domain_id,
                query_vector=input_data.query_vector,
                include_session_messages=True,
                include_task_snapshot=True,
                include_domain_knowledge=input_data.query_vector is not None and input_data.domain_id is not None,
                include_user_memory=(
                    input_data.query_vector is not None
                    and input_data.domain_id is not None
                    and input_data.user_id is not None
                ),
                limit=max(1, int(input_data.max_lines)),
            )
        )

        lines: list[str] = []
        for item in search_result.items[: max(1, int(input_data.max_lines))]:
            if item.source == "mysql_session_message":
                role = str(item.payload.get("role") or "unknown")
                content = str(item.payload.get("content") or "").strip()
                if content:
                    lines.append(f"[session:{role}] {content}")
            elif item.source == "mongo_task_step":
                objective = str(item.payload.get("objective") or "").strip()
                task_status = str(item.payload.get("task_status") or "").strip()
                result_summary = str(item.payload.get("result_summary") or "").strip()
                text = result_summary or objective
                if text:
                    lines.append(f"[task:{task_status}] {text}")
            else:
                text = str(item.payload.get("text") or item.payload.get("content") or "").strip()
                if text:
                    lines.append(f"[{item.source}] {text}")

        text = "\n".join(lines).strip()
        return MemorySummaryResult(
            text=text,
            evidence_count=len(search_result.items),
            errors=search_result.errors,
        )

    def forget(self, input_data: MemoryForgetInput) -> MemoryForgetResult:
        """统一遗忘入口（第一步最小实现）。

        当前行为：
        - 仅对会话级删除做封装转发（MySQL 软删会话）；
        - Vector/Mongo/Redis 的精细忘记策略留待下一阶段扩展。
        """
        deleted: dict[str, int] = {}
        errors: list[str] = []

        # 第一阶段最小实现：支持“会话级软删除”转发到 MySQL。
        if input_data.hard_delete_session:
            try:
                if not input_data.session_id:
                    raise ValueError("session_id is required when hard_delete_session=True")
                if input_data.user_id is None:
                    raise ValueError("user_id is required when hard_delete_session=True")
                ok = soft_delete_session(
                    session_id=input_data.session_id,
                    user_id=int(input_data.user_id),
                )
                deleted["mysql_chat_session"] = 1 if ok else 0
            except Exception as exc:
                logger.warning("memory.forget hard delete failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"mysql_chat_session:{exc}")

        return MemoryForgetResult(success=not errors, deleted=deleted, errors=errors)

    def consolidate(self, input_data: MemoryConsolidateInput) -> MemoryConsolidateResult:
        """记忆沉淀入口（阶段总结 -> 长期记忆）。

        典型调用入口（后续接入）：
        - run.completed
        - run.paused（防止已执行步骤结果丢失）
        """
        errors: list[str] = []
        writes: dict[str, int] = {}

        consolidated_text = str(input_data.text or "").strip()
        if not consolidated_text:
            # 未显式传入总结文本时，使用 summary() 自动汇总。
            summary = self.summary(
                MemorySummaryInput(
                    session_id=input_data.session_id,
                    user_id=input_data.user_id,
                    domain_id=input_data.domain_id,
                    query_vector=input_data.vector,
                    max_lines=8,
                )
            )
            consolidated_text = summary.text
            errors.extend(summary.errors)

        if (
            input_data.write_vector_memory
            and consolidated_text
            and input_data.vector
            and input_data.domain_id
            and input_data.user_id is not None
        ):
            try:
                # 将沉淀结果写入用户长期记忆库，作为后续检索依据。
                payload = dict(input_data.payload or {})
                payload.setdefault("text", consolidated_text)
                payload.setdefault("session_id", input_data.session_id)
                payload.setdefault("source", "memory.consolidate")
                payload.setdefault("created_at", _utc_now_iso())
                if input_data.source_run_id:
                    payload.setdefault("source_run_id", input_data.source_run_id)
                upsert_user_memory_doc(
                    vector=input_data.vector,
                    domain_id=input_data.domain_id,
                    user_id=int(input_data.user_id),
                    payload=payload,
                )
                writes["vector_user_memory"] = writes.get("vector_user_memory", 0) + 1
            except Exception as exc:
                logger.warning("memory.consolidate vector upsert failed: session_id=%s err=%s", input_data.session_id, exc)
                errors.append(f"vector_user_memory:{exc}")

        return MemoryConsolidateResult(
            success=not errors,
            consolidated_text=consolidated_text,
            writes=writes,
            errors=errors,
        )
