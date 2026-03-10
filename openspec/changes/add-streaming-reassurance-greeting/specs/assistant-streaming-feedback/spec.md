## ADDED Requirements

### Requirement: Stream reassurance feedback before formal execution output
The system SHALL send a user-facing assistant reassurance message as streaming output immediately after a chat run is accepted and before the formal assistant result is emitted.

#### Scenario: Run starts with a user request
- **WHEN** the client starts a WebSocket chat run with a non-empty latest user message
- **THEN** the server emits one or more ordered streaming assistant greeting events before `assistant.final`, `run.completed`, or `run.error`

#### Scenario: Client reconnects during greeting stream
- **WHEN** the client resumes a run after one or more greeting chunks were already emitted
- **THEN** replayed events are sufficient for the client to reconstruct the current greeting bubble content in order

### Requirement: Greeting text falls back safely when polish fails
The system SHALL build the reassurance greeting from the latest user request, using a small model when available and a deterministic template when the polish step is unavailable or fails.

#### Scenario: Small model available
- **WHEN** greeting polish dependencies are configured and the polish call succeeds
- **THEN** the emitted greeting text is a short reassurance message aligned with the user request

#### Scenario: Small model unavailable or errors
- **WHEN** greeting polish configuration is missing or the polish call raises an error
- **THEN** the server emits a stable fallback greeting instead of skipping the greeting stream

### Requirement: Frontend renders the greeting as an incremental assistant bubble
The frontend SHALL render the reassurance greeting as an incrementally updated assistant message and keep that message visible when the formal answer arrives later.

#### Scenario: Greeting stream is in progress
- **WHEN** the frontend receives greeting streaming events
- **THEN** it creates or updates a temporary assistant bubble using the accumulated greeting text

#### Scenario: Formal answer arrives after greeting
- **WHEN** the frontend later receives `assistant.final`
- **THEN** it preserves the greeting bubble and appends the formal answer as a separate assistant message
