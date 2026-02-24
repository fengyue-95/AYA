## 1. Planning & Contracts
- [ ] 1.1 Define orchestration contracts for Plan, Step, Action, ExecutionResult, CorrectionDecision, and CycleState
- [ ] 1.2 Define state transition rules and terminal conditions
- [ ] 1.3 Define runtime knobs (max rounds, retry limits, loop window, drift review period)

## 2. Planner
- [ ] 2.1 Implement initial task decomposition with per-step completion criteria
- [ ] 2.2 Implement partial replan strategy for failed steps and dependent steps only
- [ ] 2.3 Persist and update plan snapshot status (`pending/active/done/failed/skipped`)

## 3. Executor
- [ ] 3.1 Implement single-step action execution entry and standardized result envelope
- [ ] 3.2 Capture explicit error details (exception type, stderr, timeout, tool metadata)
- [ ] 3.3 Tag execution outputs for evaluator consumption (result quality hints, emptiness flags)

## 4. Evaluator & Corrector
- [ ] 4.1 Implement success criteria checks (step completion + output validity)
- [ ] 4.2 Implement implicit error detection (loop, empty success, task drift)
- [ ] 4.3 Implement correction escalation policy (`retry -> fallback -> replan -> ask-user -> abort`)

## 5. Cycle Orchestrator
- [ ] 5.1 Implement orchestration loop (`plan -> execute -> evaluate -> correct`)
- [ ] 5.2 Enforce hard-stop guards (max rounds, max retries, safety abort)
- [ ] 5.3 Emit structured cycle trace for observability and debugging

## 6. Chat Integration (Feature-Flagged)
- [ ] 6.1 Add feature flag and route selection in chat service
- [ ] 6.2 Integrate manus orchestration output into assistant response pipeline
- [ ] 6.3 Ensure fallback to existing single-shot path when orchestration is disabled or aborted

## 7. Tests & Validation
- [ ] 7.1 Unit tests for planner/executor/evaluator/corrector contracts
- [ ] 7.2 Scenario tests for explicit error recovery and implicit error handling
- [ ] 7.3 Integration test for full cycle completion and controlled abort behavior
