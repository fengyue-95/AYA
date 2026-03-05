"""聊天链路上下文实体。

用于封装 handle_chat 产生的大量中间结果，避免函数返回值过长。
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class DecisionMeta(BaseModel):
    """路由与检索决策元数据。"""

    domain_id: str = Field(description="最终命中的领域 ID")
    s_inertia: float | None = Field(description="语义惯性分值")
    s_offset: float | None = Field(description="语义偏移分值")
    route_type: str = Field(description="路由类型（GLOBAL_CACHE/SESSION_CACHE/LLM_ARBITER/NO_CACHE）")
    reason: str = Field(description="路由原因标识")
    domain_hint: str = Field(description="领域关键词提示")
    standalone_query: str = Field(description="查询压缩后的独立检索语句")
    orchestration_goal: str = Field(default="", description="编排执行使用的目标语句")
    turn_type: str = Field(default="", description="回合类型（new_intent/supplement）")
    supplement_mode: str = Field(default="none", description="补充模式（incremental/full_replan/none）")
    effective_goal: str = Field(default="", description="实际送入编排器执行的目标语句")
    mode_reason: str = Field(default="", description="补充模式判定原因")
    hit_count: int = Field(description="召回的知识片段数量")
    max_score: float | None = Field(description="召回结果的最高相似度得分")
    doc_ids: list[str] = Field(description="召回关联的文档 ID 列表")


class ManusCallContext(BaseModel):
    """manus 步骤调用记录。"""

    round_index: int = Field(description="调用发生时的循环轮次")
    method: str = Field(description="方法名，例如 executor.execute")
    tool_name: str = Field(default="", description="调用工具名")
    request: dict = Field(default_factory=dict, description="请求参数")
    response: dict = Field(default_factory=dict, description="响应内容")


class ManusPlanStepContext(BaseModel):
    """manus 计划步骤展示实体。"""

    step_id: str = Field(description="步骤 ID")
    objective: str = Field(description="步骤目标")
    completion_criteria: str = Field(description="完成判据")
    tool_name: str = Field(default="llm", description="建议工具名")
    tool_args: dict = Field(default_factory=dict, description="建议工具入参")
    status: str = Field(description="步骤状态")
    retry_count: int = Field(default=0, description="重试次数")
    fallback_count: int = Field(default=0, description="降级次数")
    result_summary: str = Field(default="", description="结果摘要")
    last_error: str = Field(default="", description="最后一次错误")
    calls: list[ManusCallContext] = Field(default_factory=list, description="步骤调用明细")


class ManusPlanContext(BaseModel):
    """manus 计划与执行态。"""

    class ReplanItem(BaseModel):
        """一次重规划映射。"""

        round_index: int = Field(default=0, description="发生重规划时的轮次")
        reason: str = Field(default="", description="触发重规划的原因")
        replaced_step_id: str = Field(default="", description="被替换的原步骤 ID")
        new_step_ids: list[str] = Field(default_factory=list, description="新注入步骤 ID 列表")

    goal: str = Field(description="任务目标")
    task_id: str = Field(default="", description="任务运行 ID（run_id）")
    base_goal: str = Field(default="", description="任务基座目标")
    status: str = Field(description="执行状态")
    can_continue: bool = Field(default=False, description="是否可继续执行")
    resume_from_task_id: str = Field(default="", description="继承来源 task_id")
    root_task_id: str = Field(default="", description="任务链根 task_id")
    attempt_no: int = Field(default=1, description="任务链尝试次数")
    round_index: int = Field(description="当前循环轮次")
    completed_steps: int = Field(description="已完成步骤数")
    replan_count: int = Field(description="重规划次数")
    awaiting_slots: list[str] = Field(default_factory=list, description="当前待补充槽位")
    clarification_questions: list[dict] = Field(default_factory=list, description="待补充问题列表")
    replan_history: list[ReplanItem] = Field(default_factory=list, description="重规划映射历史")
    failure_reason: str = Field(default="", description="失败原因")
    final_answer: str = Field(default="", description="最终答案")
    steps: list[ManusPlanStepContext] = Field(default_factory=list, description="步骤列表")


class GeneratedFileContext(BaseModel):
    """任务执行中生成的文件。"""

    session_id: str = Field(default="", description="会话 ID")
    run_id: str = Field(default="", description="运行 ID")
    path: str = Field(default="", description="文件绝对路径")
    relative_path: str = Field(default="", description="会话目录下相对路径")
    name: str = Field(default="", description="文件名")
    size: int = Field(default=0, description="文件大小（字节）")
    download_url: str = Field(default="", description="下载地址")


class ChatContext(BaseModel):
    """聊天链路上下文。"""

    domain_id: str = Field(description="命中的领域 ID")
    system_prompt: str = Field(description="组装后的 system prompt")
    user_prompt: str = Field(description="拼接后的用户 prompt")
    tools: list[str] = Field(description="可用工具列表")
    mcp_servers: list[str] = Field(description="可用MCP服务列表")
    current_vector: list[float] = Field(description="当前输入的向量表示")
    s_inertia: float | None = Field(description="语义拉力惯性分值")
    s_offset: float | None = Field(description="语义拉力偏移分值")
    rewrite_strategy: str = Field(description="查询重写策略（none/keyword/llm）")
    standalone_query: str = Field(description="查询压缩后的独立检索语句")
    orchestration_goal: str = Field(default="", description="编排执行使用的目标语句")
    turn_type: str = Field(default="", description="回合类型（new_intent/supplement）")
    supplement_mode: str = Field(default="none", description="补充模式（incremental/full_replan/none）")
    effective_goal: str = Field(default="", description="实际送入编排器执行的目标语句")
    mode_reason: str = Field(default="", description="补充模式判定原因")
    rag_docs: list[dict] = Field(description="领域知识结构化引用（TopK）")
    memory_docs: list[dict] = Field(description="长期记忆结构化引用（TopK）")
    domain_hint: str = Field(description="领域关键词提示")
    assistant_reply: str = Field(description="LLM 最终回答")
    generated_files: list[GeneratedFileContext] = Field(default_factory=list, description="本轮生成文件列表")
    decision_meta: DecisionMeta = Field(description="决策元数据对象")
    manus_plan: ManusPlanContext | None = Field(default=None, description="manus 计划与执行信息")


class ChatHandleResult(BaseModel):
    """handle_chat 返回实体（基础字段 + 上下文）。"""

    session_id: str = Field(description="会话 ID（UUID 字符串）")
    user_id: int = Field(description="用户 ID（long）")
    message_count: int = Field(description="本次请求对话条数")
    context: ChatContext = Field(description="聊天链路上下文")
