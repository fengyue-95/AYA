## ADDED Requirements

### Requirement: Budgeted LLM Context Assembly
The system SHALL assemble LLM input context by explicit budget policies instead of unbounded message accumulation.

#### Scenario: Rebuild round context under budget
- **WHEN** `generate_answer_with_tools()` starts a new model round
- **THEN** the system constructs messages from fixed prefix, current working set, and evidence summaries
- **AND** the constructed context remains within configured input budget

#### Scenario: Drop low-priority context deterministically
- **WHEN** candidate context segments exceed the configured budget
- **THEN** the system drops segments by deterministic priority order
- **AND** records dropped segment identifiers and reasons in truncation diagnostics

### Requirement: Evidence Summary Injection
The system SHALL inject compact evidence summaries into model context and keep full raw tool outputs outside the round prompt by default.

#### Scenario: Large tool output is available
- **WHEN** a tool returns a large raw payload
- **THEN** the system stores raw payload outside the active round context
- **AND** injects only summarized evidence and references into the model input

### Requirement: LLM Usage and Cost Telemetry
The system SHALL emit normalized usage and cost metadata for each model-involved step.

#### Scenario: Model response includes usage metadata
- **WHEN** a model round returns usage details
- **THEN** the system normalizes input/output/total token fields into `llm_usage`
- **AND** attaches estimated cost fields into execution metadata

#### Scenario: Context truncation occurred
- **WHEN** context segments are truncated before model invoke
- **THEN** the system emits truncation reasons and counts as observability fields
- **AND** preserves these fields through tool response/run projection events

### Requirement: Hard Budget Termination
The system SHALL enforce configurable hard limits for token and cost budgets at step and run levels.

#### Scenario: Step-level budget exceeded
- **WHEN** cumulative budget for a step exceeds configured hard limits
- **THEN** the system terminates that step with a structured `StepBudgetExceeded` failure

#### Scenario: Run-level budget exceeded
- **WHEN** cumulative budget for a run exceeds configured hard limits
- **THEN** the system emits terminal `run.error` with code `RUN_BUDGET_EXCEEDED`
- **AND** includes budget snapshot diagnostics for recovery and analysis
