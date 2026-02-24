## Context
该变更目标是在现有聊天系统上增加一个可控、可恢复、可观测的任务编排层，用于处理多步骤任务。编排层需要与现有 LLM + 工具加载链路兼容，并避免把错误恢复逻辑分散在业务代码中。

## Goals / Non-Goals
- Goals:
- 建立 `planner/executor/cycle/corrector` 的清晰职责边界。
- 提供统一状态对象与严格的状态迁移规则。
- 提供错误分层与升级策略，避免无限重试与无效循环。
- 支持后续灰度接入现有 `handle_chat` 主流程。
- Non-Goals:
- 本变更不替换现有 RAG、路由、工具加载实现细节。
- 本变更不引入多 Agent 协作编排，仅关注单编排器主循环。

## Decisions
- Decision: 采用状态机主循环建模（Cycle 驱动）。
- Rationale: 与 LangGraph 思路一致，节点职责明确，便于可观测与回放调试。

- Decision: 使用统一契约对象贯穿全链路（Plan、Step、Action、ExecutionResult、CycleState）。
- Rationale: 避免模块间隐式耦合，便于断点恢复与测试。

- Decision: 错误处理采用分层升级：`retry -> fallback -> replan -> ask-user -> abort`。
- Rationale: 先局部修复，再策略切换，最后升级到用户确认，兼顾自动化与可控性。

- Decision: 在 evaluator 里显式定义隐性错误检测（loop/empty success/drift）。
- Rationale: 程序无异常并不等于任务成功，需增加“行为正确性”关卡。

## High-Level Flow
1. Planner 根据用户目标生成初始步骤列表（带完成判据）。
2. Cycle 选择当前待执行步骤并请求 Executor 执行。
3. Evaluator 对执行结果做完成性与风险判断。
4. Corrector 在失败或风险场景生成修复决策。
5. Cycle 按决策更新状态并继续迭代，直到完成或中止。

## Risks / Trade-offs
- 风险: 过度重试导致时延升高。
- Mitigation: 限制每步重试与全局最大轮次，超阈值强制升级策略。

- 风险: 计划频繁重写导致不稳定。
- Mitigation: 重规划默认仅改失败步骤及其依赖，保留已完成步骤。

- 风险: 隐性错误规则过严导致误报。
- Mitigation: 规则阈值配置化，并保留人工澄清出口。

## Integration Plan
1. 先在 `manus` 内实现可独立运行的编排骨架。
2. 通过开关把 `service/chat` 的执行路径切到 `manus cycle`。
3. 双路径观测一段时间后再决定是否默认切换。

## Open Questions
- 纠错触发时是否每次都调用 LLM 生成修复建议，还是优先走规则模板。
- 任务跑偏检测使用固定步数周期，还是基于状态变化率触发。
