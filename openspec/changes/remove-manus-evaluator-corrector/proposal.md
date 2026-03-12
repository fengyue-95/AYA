# Change: 移除 Manus 编排中的 Evaluator/Corrector 双阶段

## Why
当前 Manus 编排链路把“步骤是否完成”和“失败后如何修复”拆成了 `evaluator -> corrector` 两层，这带来了两类问题：

1. 运行时语义重复：`tool=llm` 步骤已经通过白盒协议让模型显式返回 `final_answer` / `tool_call` / `ask-user`，但外层仍然再做一次完成性判断，导致“模型已判完成，外层又判失败”的冲突。
2. 误判与过度恢复：关键字规则、隐性失败检测和自动重规划会把文本措辞误识别为失败，并触发 retry/fallback/replan，增加不可预测性。

本次变更要把步骤完成判断收敛到执行层：让 LLM 自己在步骤内部判断何时完成，`final_answer` 就代表该步骤完成；cycle 不再保留 evaluator/corrector 这套二次判定机制。

## What Changes
- **BREAKING** 移除 `manus/evaluator.py`、`manus/corrector.py` 及其相关契约、测试和事件记录。
- **BREAKING** Cycle 从 `plan -> execute -> evaluate -> correct` 收敛为 `plan -> execute -> state transition`。
- 对 `tool=llm` 步骤，只有白盒决策里的 `final_answer` 才表示步骤成功完成；中间 `tool_call` 仅作为步骤内部过程，不再由外层 evaluator 决定是否完成。
- 对非 LLM 直调工具步骤，工具调用成功即视为步骤完成；失败即进入终止或 `needs_user_input` 路径，不再自动 retry/fallback/replan。
- 保留 `needs_user_input` 作为唯一的人机补充中断路径。
- 移除隐性失败分类（如 `implicit_empty`、`implicit_loop`、`implicit_drift`、`tool_capability_limit`）以及基于这些分类的自动升级纠错。

## Impact
- Affected specs:
  - `manus-orchestration`
  - `agent-execution`
- Affected code:
  - `manus/cycle.py`
  - `manus/llm_client.py`
  - `manus/contracts.py`
  - `manus/evaluator.py`
  - `manus/corrector.py`
  - `test/manus/*`
  - 相关前端/事件载荷生成逻辑
- Behavior impact:
  - LLM 步骤完成语义改为“`final_answer` 即完成”
  - 自动 retry/fallback/replan 退出主链路
  - 失败处理更直接，但自动恢复能力显著减少
