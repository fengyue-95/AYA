## 1. Spec 与契约收敛
- [x] 1.1 修改 `manus-orchestration` spec，删除 evaluator/corrector 相关要求。
- [x] 1.2 修改 `agent-execution` spec，明确 `final_answer` 是 LLM 步骤唯一成功终态。
- [x] 1.3 清理 `manus/contracts.py` 中 `EvaluationOutcome`、`CorrectionStrategy`、`CorrectionDecision` 等契约。

## 2. 运行时实现调整
- [x] 2.1 改写 `manus/cycle.py`，移除 evaluator/corrector 注入、调用、trace 和状态分支。
- [x] 2.2 改写 `manus/llm_client.py`，确保 `tool=llm` 步骤只有在产生 `final_answer` 时才返回成功完成。
- [x] 2.3 保留并验证 `needs_user_input` 路径，不受本次变更影响。
- [x] 2.4 删除 `manus/evaluator.py`、`manus/corrector.py` 及其相关引用。

## 3. 事件、前端与历史兼容
- [x] 3.1 清理 `step.call_history` 中 `evaluator.evaluate` / `corrector.decide` 的写入。
- [x] 3.2 清理前端和 API payload 中依赖 `failure_kind`、`strategy` 的显示逻辑或降级为可选。
- [x] 3.3 验证历史 run / resume snapshot 在缺失 evaluator/corrector 轨迹时仍能正常展示。

## 4. 测试与回归
- [x] 4.1 删除或重写 `test/manus/evaluator_test.py`、`test/manus/corrector_test.py`。
- [x] 4.2 更新 `cycle`、`llm_client`、`manus_mvp_cycle` 相关测试，覆盖“执行结果即终态”语义。
- [x] 4.3 回归 `needs_user_input`、DAG 调度、浏览器步骤、历史计划展示。
- [x] 4.4 运行 OpenSpec 校验与定点 pytest。
