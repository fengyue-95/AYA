# Change: Add DAG-Based Plan Scheduling for Manus Orchestration

## Why
Current plan execution is step-by-step linear, which prevents independent tasks from running in parallel and makes dependency handling implicit.
We need explicit task dependencies, cycle safety checks, and parallel wave execution to improve reliability and throughput.

## What Changes
- Add `depends_on` support to plan steps so planner outputs a dependency DAG.
- Add DAG normalization and cycle detection utilities.
- Validate plan DAG before run starts and fail fast on cyclic dependencies.
- Schedule ready steps by dependency wave instead of strict single-step sequencing.
- Use LangGraph for parallel execution of ready steps when enabled, with serial fallback.
- Expose parallel execution controls in orchestration runtime config.
- Include dependency information in plan payload events for frontend visibility.

## Impact
- Affected specs: `manus-orchestration` (new capability)
- Affected code:
  - `manus/contracts.py`
  - `manus/planner.py`
  - `manus/cycle.py`
  - `manus/runtime.py`
  - `manus/dag.py` (new)
  - `test/manus/dag_parallel_test.py` (new)
  - `test/manus/runtime_test.py`
