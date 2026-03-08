## 1. Implementation
- [x] 1.1 Extend plan step contract with `depends_on` dependency field.
- [x] 1.2 Add DAG utility module for dependency normalization, ready-step detection, linear fallback, and cycle detection.
- [x] 1.3 Update planner payload parsing to support `step_id` and `depends_on` and fallback to linear chain on invalid DAG.
- [x] 1.4 Update cycle run loop to schedule by ready-wave and execute wave via LangGraph parallel path when available.
- [x] 1.5 Add preflight DAG cycle validation and emit `PLAN_HAS_CYCLE` on failure.
- [x] 1.6 Include `depends_on` in cycle plan payload and resume snapshot restoration.
- [x] 1.7 Add runtime config knobs for parallel execution enablement and max workers.

## 2. Validation
- [x] 2.1 Add tests for planner dependency parsing and cyclic DAG fallback.
- [x] 2.2 Add tests for cycle cyclic-resume failure, dependency-wave scheduling, and LangGraph branch usage.
- [x] 2.3 Add tests for runtime optional parallel config loading.
- [x] 2.4 Run targeted tests for modified modules.
