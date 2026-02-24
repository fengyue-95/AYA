## ADDED Requirements
### Requirement: Plan decomposition and plan snapshot management
The system SHALL decompose a user goal into executable steps with explicit completion criteria and maintain a mutable plan snapshot containing step status transitions.

#### Scenario: Create initial plan snapshot
- **WHEN** a new multi-step task enters orchestration
- **THEN** the system generates a plan snapshot with ordered steps, each containing objective and completion criteria
- **AND** each step is initialized with a valid status (`pending`, `active`, `done`, `failed`, or `skipped`)

#### Scenario: Update step status after execution
- **WHEN** a step execution result is evaluated
- **THEN** the system updates the corresponding step status in the plan snapshot
- **AND** preserves completed step history for downstream evaluation and reporting

### Requirement: Executor standardized result contract
The system SHALL execute step actions through a unified executor contract that always returns structured results for both success and failure paths.

#### Scenario: Execute action successfully
- **WHEN** an action completes without runtime errors
- **THEN** the executor returns a structured success result with output payload and execution metadata

#### Scenario: Handle explicit execution failure
- **WHEN** an action fails due to exception, timeout, or non-success tool response
- **THEN** the executor returns a structured failure result containing error type, diagnostics, and retryability hints

### Requirement: Cycle orchestration with bounded iteration
The system SHALL run a bounded orchestration cycle that iterates through plan, execute, evaluate, and correction phases until completion or guarded termination.

#### Scenario: Iterate orchestration cycle for unfinished task
- **WHEN** at least one step remains incomplete and no hard-stop condition is met
- **THEN** the system continues the next orchestration iteration using the latest cycle state

#### Scenario: Stop orchestration at hard-stop boundary
- **WHEN** max cycle rounds, retry limits, or safety abort conditions are reached
- **THEN** the system terminates orchestration deterministically and emits a non-success terminal state

### Requirement: Explicit and implicit error correction
The system SHALL classify failures into explicit and implicit categories and apply escalating correction strategies.

#### Scenario: Recover from explicit error with escalation
- **WHEN** the executor returns an explicit failure
- **THEN** the system applies correction in escalation order (`retry`, `fallback`, `replan`, `ask-user`, `abort`)
- **AND** stops escalation once a strategy succeeds or terminal policy is reached

#### Scenario: Detect and handle implicit failure
- **WHEN** execution appears successful but loop behavior, empty-success output, or task drift is detected
- **THEN** the system treats the state as implicit failure and routes to correction or replan instead of marking task complete

### Requirement: Partial replan with dependency preservation
The system SHALL support partial replan that modifies failed or blocked steps while preserving already completed steps unless they are invalidated by dependency changes.

#### Scenario: Replan only affected steps
- **WHEN** correction requires replan after a step failure
- **THEN** the system rewrites failed step(s) and dependent future step(s)
- **AND** retains unrelated completed step(s) as done

#### Scenario: Invalidate completed step on dependency break
- **WHEN** a dependency change invalidates a previously completed step
- **THEN** the system marks that step for re-execution with an explicit invalidation reason
