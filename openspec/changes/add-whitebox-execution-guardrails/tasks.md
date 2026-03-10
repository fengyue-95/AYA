## 1. Context Budget Manager
- [ ] 1.1 Add `ContextBudgetManager` contract and segment model (fixed prefix, working set, evidence summary).
- [ ] 1.2 Integrate budgeted message rebuild into `generate_answer_with_tools()` for each model round.
- [ ] 1.3 Persist dropped segment reasons and truncation diagnostics in per-round metadata.
- [ ] 1.4 Add environment knobs for input budget, output reserve, and evidence window.

## 2. White-Box Tool Policy Execution
- [ ] 2.1 Add policy engine interfaces for `precheck` and `postprocess`.
- [ ] 2.2 Integrate policy hooks in `StepExecutor.execute()` before and after runner invocation.
- [ ] 2.3 Implement initial policies for high-frequency tools (weather/search/browser) with deterministic validation and cleanup.
- [ ] 2.4 Standardize failure taxonomy for policy rejections (`PreconditionFailed`, `DependencyNotReady`, `PostprocessFailed`).

## 3. Token/Cost/Truncation Observability
- [ ] 3.1 Extract usage metadata from model responses and normalize into a unified `llm_usage` payload.
- [ ] 3.2 Compute per-call and cumulative cost estimates and attach to execution metadata.
- [ ] 3.3 Extend tool/run event payloads with `llm_usage`, `llm_cost`, `context_truncation`, and `budget_snapshot`.
- [ ] 3.4 Ensure reducer/state projection keeps new fields replay-safe and backward-compatible.

## 4. Hard Budget Guardrails
- [ ] 4.1 Add configurable step/run hard limits for token and cost budgets.
- [ ] 4.2 Enforce step-level fail-fast with explicit `StepBudgetExceeded` error contract.
- [ ] 4.3 Enforce run-level fail-fast with `run.error` code `RUN_BUDGET_EXCEEDED`.
- [ ] 4.4 Add phased flags to support observe-only and soft-limit rollout before hard-limit enablement.

## 5. Tests & Validation
- [ ] 5.1 Add unit tests for context segment selection, truncation order, and budget accounting.
- [ ] 5.2 Add unit tests for policy precheck/postprocess acceptance and rejection paths.
- [ ] 5.3 Add integration tests for step/run budget limit termination behavior.
- [ ] 5.4 Add API/WS tests verifying new observability fields are emitted and remain optional.
- [ ] 5.5 Run targeted regression tests for `service/chat`, `manus`, and `api/manus_ws`.
