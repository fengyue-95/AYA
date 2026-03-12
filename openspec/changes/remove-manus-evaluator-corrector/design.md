## Context
当前 Manus 主循环由 `Planner`、`Executor`、`Evaluator`、`Corrector`、`Cycle` 五层组成。`tool=llm` 步骤已经具备白盒协议，模型在单步内部可以明确返回：

- `final_answer`
- `tool_call`
- `ask-user`

但外层仍然通过 evaluator 再做一次成功/失败分类，再由 corrector 决定 retry/fallback/replan/abort。这样会带来：

- 执行层与评估层职责重复；
- 规则误判导致无意义重规划；
- 前端出现“模型已给答案但步骤又失败”的不一致体验；
- 运行轨迹和错误原因变得更难理解。

## Goals / Non-Goals
- Goals:
  - 去掉 `evaluator` / `corrector` 双阶段；
  - 让步骤完成语义直接由执行层产生；
  - 对 `tool=llm` 步骤，明确 `final_answer` 是唯一成功终态；
  - 保留 `needs_user_input` 路径；
  - 收敛 cycle 代码与事件模型。
- Non-Goals:
  - 本次不重写 planner；
  - 本次不引入新的自动恢复框架；
  - 本次不改变 DAG 调度、恢复快照和 artifact 机制。

## Decisions
- Decision: LLM 步骤完成信号统一为 `final_answer`
  - Rationale: 让“是否完成”只由白盒步骤决策决定，去掉外层二次解释空间。

- Decision: 非 LLM 工具步骤成功即完成
  - Rationale: 这些步骤本身没有白盒内部循环，执行结果已经是最终事实，不再需要 evaluator 追加判定。

- Decision: `bounded_react` 轮次耗尽改为显式执行失败
  - Rationale: 既然没有 evaluator，就不应再把“耗尽但未完成”交给外层解释，应由 step runner 直接返回终态失败。

- Decision: 移除自动 retry/fallback/replan
  - Rationale: 这些都属于 corrector 机制的延伸。去掉 corrector 后，cycle 应保持最小且确定的状态转移。

- Decision: `needs_user_input` 继续保留为唯一中断型非失败终态
  - Rationale: 这是显式控制信号，不属于 evaluator/corrector 语义，也与用户补充后续跑路径强相关。

## New High-Level Flow
1. Planner 生成初始步骤计划。
2. Cycle 选择 ready 步骤并交给 Executor 执行。
3. Executor / step runner 直接返回步骤终态：
   - `success=True`：步骤完成
   - `needs_user_input`：进入澄清状态
   - `success=False`：步骤失败并终止 run
4. Cycle 仅负责状态写回、事件发射和最终结果汇总。

## Risks / Trade-offs
- 风险：删除自动恢复后，原本能靠 retry/fallback/replan 自愈的步骤会更早失败。
  - Mitigation：把需要恢复的逻辑尽量收口到 step runner 内部，例如 `bounded_react` 自己继续决策直到给出 `final_answer` 或显式失败。

- 风险：现有前端/日志面板中依赖 `failure_kind`、`strategy`、`evaluator.evaluate`、`corrector.decide` 轨迹的展示会失效。
  - Mitigation：在 cycle payload 和前端展示层同步删减这些字段或降级为可选字段。

- 风险：已有测试大量围绕 evaluator/corrector 契约构建。
  - Mitigation：删除对应测试，并补充新的“执行结果即终态”的单元与集成测试。

## Migration Plan
1. 先修改 spec，明确新的终态语义；
2. 清理 `contracts.py` 中的评估/纠错契约；
3. 改写 `cycle.py`，移除 evaluator/corrector 注入、调用和事件记录；
4. 改写 `llm_client.py`，确保 LLM 步骤只在 `final_answer` 时返回成功；
5. 删除 `evaluator.py`、`corrector.py` 及其测试；
6. 回归 `needs_user_input`、DAG 调度、resume snapshot 和前端计划展示。

## Open Questions
- `decide_once` 模式是否保留，还是统一收口到“内部决策直到 `final_answer`”的单一路径？
- 对非 LLM 工具步骤，是否需要保留极少量显式重试（例如网络抖动）作为 executor 内部能力，而不是 cycle 级能力？
