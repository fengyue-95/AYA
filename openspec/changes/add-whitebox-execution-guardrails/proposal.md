# Change: Add White-Box Execution Guardrails for LLM and Tools

## Why
当前执行链路已具备基本编排与重试能力，但在长任务和高噪声工具场景中仍存在三个核心问题：  
1) LLM 工具循环上下文按轮次累加，缺少显式输入预算管理；  
2) 工具调用前置校验、依赖约束和后置处理分散，白盒策略不足；  
3) token/cost/截断原因缺少统一观测与硬阈值治理，容易出现无效消耗。

## What Changes
- Add a context budget manager for the manual LLM tool loop with fixed prefix, working set, and evidence summaries.
- Add policy-driven tool execution with explicit preconditions, dependency checks, and deterministic post-processing hooks.
- Add token/cost/truncation observability per step and per run, plus hard budget thresholds with deterministic fail-fast behavior.
- Add phased rollout controls so observability can ship first, then soft-limit, then hard-limit.

## Impact
- Affected specs: `agent-execution`, `manus-orchestration`
- Affected code:
  - `service/chat/llm_generation.py`
  - `service/chat/context_budget.py` (new)
  - `manus/llm_client.py`
  - `manus/executor.py`
  - `manus/contracts.py`
  - `manus/cycle.py`
  - `api/manus_ws.py`
  - `api/entity/manus_event_schema.py`
  - `manus/state_machine.py`
  - `test/manus/*`, `test/api/*`
