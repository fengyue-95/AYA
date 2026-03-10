## ADDED Requirements

### Requirement: Policy-Driven Tool Preconditions
The orchestration executor SHALL validate tool preconditions and dependency constraints before executing a tool action.

#### Scenario: Missing required tool argument
- **WHEN** a step action references a tool but required arguments are missing
- **THEN** the executor rejects execution before tool invocation
- **AND** returns a structured failure classified as `PreconditionFailed`

#### Scenario: Tool dependency not ready
- **WHEN** a tool action requires outputs from unfinished prerequisite steps
- **THEN** the executor does not invoke the tool
- **AND** returns a structured failure classified as `DependencyNotReady`

### Requirement: Deterministic Tool Post-Processing
The orchestration executor SHALL apply deterministic post-processing policies to tool outputs before they are consumed by downstream planning or LLM context.

#### Scenario: Browser or web payload requires cleanup
- **WHEN** a tool returns raw browser or web payload containing noisy markup or transient fields
- **THEN** the executor applies configured cleanup and normalization
- **AND** exposes the normalized payload to downstream stages

#### Scenario: Post-processing fails
- **WHEN** post-processing cannot produce valid normalized output
- **THEN** the executor returns a structured failure classified as `PostprocessFailed`
- **AND** includes diagnostic details for correction strategy selection

### Requirement: Policy and Budget Observability in Execution Trace
The orchestration cycle SHALL persist policy and budget diagnostics in execution events and plan payload projections.

#### Scenario: Policy gate decision is made
- **WHEN** precheck or postprocess policy makes an allow/reject decision
- **THEN** the decision and reason are persisted in step call history and emitted events

#### Scenario: Budget telemetry is available
- **WHEN** token/cost/truncation metadata is produced during execution
- **THEN** the cycle payload and event projection include these diagnostics as optional fields
- **AND** existing consumers remain compatible if fields are absent
