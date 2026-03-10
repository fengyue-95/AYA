## Context
该变更用于把现有“可编排但仍偏黑盒”的执行路径，升级为“预算可控、策略可控、观测可控”的白盒执行框架。  
目标不是推翻现有 manus 编排，而是在现有 `llm_generation + manus executor/cycle` 上做增量治理。

## Goals / Non-Goals
- Goals:
- 为 LLM 工具循环增加显式上下文预算管理，避免消息历史无界增长。
- 为工具执行增加统一策略层（precheck/dependency/postprocess），减少 LLM 非必要往返与不确定性。
- 提供 token/cost/截断原因的统一可观测字段与硬阈值守卫。
- Non-Goals:
- 不替换现有 planner/corrector 状态机主流程。
- 不在本变更中引入新的外部计费平台或全链路 BI 系统。

## Decisions
- Decision: 引入 `ContextBudgetManager`，每轮重建可发送上下文而非全量累加历史。
- Rationale: 将输入窗口控制权从隐式“消息累加”转为显式“预算分配”。

- Decision: 引入 `ToolPolicyEngine`，将前置条件、工具依赖、后置处理从 prompt 迁移到工程策略。
- Rationale: 规则可测试、可审计、可复用，减少 LLM 处理确定性逻辑的 token 成本。

- Decision: 统一把 usage/cost/truncation 写入事件协议和执行元数据，并支持 step/run 硬阈值中断。
- Rationale: 没有观测就无法治理；没有硬阈值就无法防失控。

## Architecture
1. Context Budget Manager
- Inputs: system prompt, current step goal, recent conversation window, evidence summaries, max input budget.
- Outputs: round messages, kept/dropped segment report, truncation reason list.
- Integration point: `generate_answer_with_tools()` before each `llm.invoke`.

2. Tool Policy Engine
- `precheck(action, state)`: 参数完整性、依赖完成性、环境前提校验。
- `postprocess(result, state)`: 结构化抽取、清洗、降噪、标准化错误分类。
- Integration point: `StepExecutor.execute()` around step runner invocation.

3. Budget Telemetry and Guardrails
- Per-call metrics: prompt_tokens, completion_tokens, total_tokens, estimated_cost, truncation_reasons.
- Per-step aggregate: cumulative tokens/cost and budget status.
- Per-run aggregate: cumulative tokens/cost/truncation_count.
- Guardrails:
  - Step hard limit -> structured `StepBudgetExceeded`.
  - Run hard limit -> `run.error` with code `RUN_BUDGET_EXCEEDED`.

## Data & Event Changes
- Extend tool response metadata with:
  - `llm_usage`
  - `llm_cost`
  - `context_truncation`
  - `budget_snapshot`
- Extend canonical event payloads to preserve above fields in `TOOL_RESPONDED` projections.
- Ensure reducer remains deterministic for replay with additional optional fields.

## Rollout Plan
1. Phase A (observe-only): emit telemetry, do not block execution.
2. Phase B (soft-limit): emit warnings/events when crossing threshold, still continue.
3. Phase C (hard-limit): enforce step/run fail-fast.

## Risks / Trade-offs
- Risk: 预算过严导致回答质量下降。
- Mitigation: 先观测后收紧，阈值配置化并支持按模型分档。

- Risk: 策略层过重影响交付速度。
- Mitigation: 先覆盖高频工具（weather/browser/search），逐步扩展。

- Risk: 事件字段扩展造成前端兼容问题。
- Mitigation: 仅新增可选字段，不改变既有字段语义。

## Validation Strategy
- Unit tests for segment selection and truncation decisions.
- Unit tests for tool precheck/postprocess policy outcomes.
- Integration tests for budget threshold behavior and emitted error codes.
- WS event schema tests for new optional observability fields.
