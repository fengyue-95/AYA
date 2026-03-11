# Change: Add Whitebox Execution Guardrails for Manus Steps

## Why
Current Manus orchestration already externalizes planning, scheduling, evaluation, and correction into explicit runtime state. The remaining black-box behavior is inside `tool=llm` step execution, which still relies on a multi-round autonomous tool loop.

We need to bound that inner loop, move step artifacts into orchestration state, and make subtask completion a code-owned decision instead of an implicit side effect of a tool call.

## What Changes
- Add explicit step execution controls: `execution_mode` and `max_internal_rounds`.
- Introduce a structured `StepDecision` contract for `llm` steps.
- Replace default `llm` step execution with whitebox `decide_once` execution and optional bounded internal loops.
- Persist prompt-safe step artifacts in orchestration state and expose them in cycle payloads and resume snapshots.
- Teach runtime arg resolution to prefer structured artifacts over free-form summaries.
- Preserve existing DAG scheduling, replan injection, cache, and realtime event flow.

## Impact
- Affected specs: `manus-orchestration`, `agent-execution`
- Affected code:
  - `manus/contracts.py`
  - `manus/planner.py`
  - `manus/executor.py`
  - `manus/cycle.py`
  - `manus/evaluator.py`
  - `manus/tool_arg_resolver.py`
  - `manus/llm_client.py`
  - `test/manus/llm_client_test.py`
  - `test/manus/manus_mvp_cycle_test.py`
  - `test/manus/evaluator_test.py`
