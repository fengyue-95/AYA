## MODIFIED Requirements

### Requirement: Cycle MUST Schedule by Ready Dependency Waves
The orchestration cycle SHALL keep task lifecycle state in external runtime state, including per-step artifacts needed for scheduling, evaluation, resume, and downstream argument resolution.

#### Scenario: Completed step writes prompt-safe artifact state
- **WHEN** a step execution returns a structured artifact payload
- **THEN** the cycle SHALL persist it under step-scoped orchestration state
- **AND** continue using `outputs` as the prompt-safe summary fallback for downstream steps

#### Scenario: Resume snapshot restores step artifact state
- **WHEN** a run resumes from a plan snapshot that includes step artifacts
- **THEN** the cycle SHALL restore those artifacts into runtime state before further scheduling

### Requirement: Cycle Plan Payload MUST Include Dependencies
Plan payload events SHALL include each step's dependency and execution metadata for observability and resume compatibility.

#### Scenario: Emit plan payload with whitebox step metadata
- **WHEN** cycle emits plan payload events
- **THEN** each step object SHALL include `depends_on`, `tool_name`, `execution_mode`, `max_internal_rounds`, and prompt-safe `artifact`
- **AND** the top-level payload SHALL include prompt-safe `step_artifacts`
