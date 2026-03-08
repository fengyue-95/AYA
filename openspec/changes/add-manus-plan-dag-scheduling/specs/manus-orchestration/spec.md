## ADDED Requirements

### Requirement: Planner MUST Produce Dependency-Aware Steps
The planner SHALL support step-level dependency metadata so each step can declare prerequisite step IDs via `depends_on`.

#### Scenario: Parse dependencies from planner payload
- **WHEN** planner receives a valid payload containing `step_id` and `depends_on`
- **THEN** it SHALL construct plan steps preserving dependency order and deduplicated valid dependencies

#### Scenario: Invalid dependency graph fallback
- **WHEN** planner payload forms a cyclic dependency graph
- **THEN** planner SHALL fallback to a linear dependency chain to keep plan executable

### Requirement: Cycle MUST Validate Plan DAG Before Execution
The orchestration cycle SHALL validate the plan dependency graph before execution starts.

#### Scenario: Resume snapshot has dependency cycle
- **WHEN** a resumed plan contains cyclic dependencies
- **THEN** run SHALL fail fast with code `PLAN_HAS_CYCLE`
- **AND** no step execution SHALL start

### Requirement: Cycle MUST Schedule by Ready Dependency Waves
The orchestration cycle SHALL pick all dependency-ready steps in a wave and process that wave before moving to next wave.

#### Scenario: Independent steps and merge step
- **WHEN** two steps have no dependencies and a third step depends on both
- **THEN** the first two steps SHALL execute in the same scheduling wave
- **AND** the dependent step SHALL execute in a later wave after both prerequisites are done

### Requirement: Ready Wave Execution MUST Use LangGraph Parallelism When Available
The orchestration cycle SHALL execute multi-step ready waves with LangGraph when available and enabled.

#### Scenario: LangGraph available and parallel enabled
- **WHEN** a ready wave has more than one step and parallel execution is enabled
- **THEN** cycle SHALL invoke LangGraph wave execution with configured max concurrency

#### Scenario: LangGraph unavailable or execution error
- **WHEN** LangGraph is unavailable or wave invocation fails
- **THEN** cycle SHALL fallback to serial execution without terminating the overall run

### Requirement: Cycle Plan Payload MUST Include Dependencies
Plan payload events SHALL include each step's `depends_on` field for observability and resume compatibility.

#### Scenario: Emit plan payload
- **WHEN** cycle emits plan payload events
- **THEN** each step object SHALL include `depends_on` as a list of step IDs
