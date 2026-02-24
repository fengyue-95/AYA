# Change: Add Manus Plan/Executor/Cycle/Correction Orchestration

## Why
当前聊天链路以“单次生成回答”为主，缺少可持续迭代的任务执行编排能力。对于多步骤任务，系统需要稳定的 `plan -> execute -> evaluate -> correct -> replan` 机制，才能降低失败率、避免死循环，并在失败时给出可解释的恢复路径。

## What Changes
- 新增 `manus` 编排层能力：`planner`、`executor`、`cycle`、`corrector`、`evaluator`、`runtime`。
- 定义统一的运行时契约（plan/step/action/result/correction/state）与状态流转规则。
- 增加显性错误与隐性错误纠错机制，支持重试、降级、重规划与用户澄清升级路径。
- 增加循环检测、空成功检测、任务跑偏检测等防失控机制。
- 定义将 `manus cycle` 集成到现有聊天链路的灰度开关与可观测字段。

## Impact
- Affected specs: `manus-orchestration` (new)
- Affected code: `manus/*`（新增模块）、`service/chat/*`（后续接入执行入口）
- Behavior impact: 多步骤任务将从一次性回答切换为可迭代执行模式（受灰度开关控制）
