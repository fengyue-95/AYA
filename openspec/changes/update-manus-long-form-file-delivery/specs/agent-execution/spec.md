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

#### Scenario: Long-form deliverable is materialized as file output
- **GIVEN** the current step is producing a long-form textual deliverable and `file_write` is available in the runtime tool catalog
- **WHEN** the step reaches terminal completion
- **THEN** the runtime SHALL persist the long-form content to a file before completing the step
- **AND** the terminal `final_answer` exposed as step output SHALL be a short completion summary instead of the full document body

### Requirement: Invalid step decisions MUST preserve diagnosis context
The system SHALL preserve enough diagnostic context when the step decision model fails to emit a valid whitebox decision.

#### Scenario: Decision payload cannot be parsed or validated
- **WHEN** the runtime cannot parse a valid `final_answer` or `tool_call` decision from the model output
- **THEN** the returned execution failure metadata SHALL include a decision error type and raw output preview
- **AND** SHALL include the parsed payload when partial JSON extraction succeeded
