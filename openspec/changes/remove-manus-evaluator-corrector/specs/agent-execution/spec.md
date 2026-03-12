## MODIFIED Requirements

### Requirement: Manus LLM Steps MUST Use Whitebox Step Decisions
The system SHALL execute `tool=llm` Manus steps through a structured whitebox decision contract, and SHALL treat `final_answer` as the only success-completion signal for an LLM step.

#### Scenario: LLM step returns final answer
- **WHEN** an `llm` step runs and the model emits a structured `final_answer`
- **THEN** the runtime SHALL mark that step as successfully completed
- **AND** return that answer without any evaluator re-interpretation

#### Scenario: LLM step returns tool call
- **WHEN** an `llm` step runs and the model emits a structured `tool_call`
- **THEN** the runtime SHALL execute that tool call as an internal step process
- **AND** SHALL NOT mark the step completed until a later whitebox decision emits `final_answer`

### Requirement: Manus Steps MUST Have Bounded Internal Control
The system SHALL keep control of internal subtask loops in code, not in prompt state.

#### Scenario: Bounded react step completes within limit
- **WHEN** an `llm` step is explicitly configured for `bounded_react`
- **THEN** the runtime SHALL cap internal rounds to the configured value, up to 3
- **AND** only feed compact observation summaries and prompt-safe artifact references into later internal rounds

#### Scenario: Bounded react step exhausts its internal limit
- **WHEN** a `bounded_react` step reaches its internal round cap without a terminal `final_answer`
- **THEN** the runtime SHALL return an explicit execution failure from the step runner
- **AND** SHALL NOT rely on an external evaluator to reinterpret the result
