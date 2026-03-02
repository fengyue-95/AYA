## ADDED Requirements
### Requirement: Browser HITL Session Lifecycle
The system SHALL provide a browser human-in-the-loop (HITL) session lifecycle with explicit APIs for start, status, control, and result retrieval.

#### Scenario: Start a browser HITL session
- **WHEN** a client submits a browser task
- **THEN** the system creates a unique session id and starts execution asynchronously

#### Scenario: Query session status
- **WHEN** a client requests session status
- **THEN** the system returns one of `idle/running/waiting_human/done/failed/stopped`

#### Scenario: Control session execution
- **WHEN** a client sends a control action (`pause_for_human`, `resume`, `stop`)
- **THEN** the system updates the session state accordingly and preserves session history

### Requirement: Browser HITL Local Toolset
The system SHALL expose browser HITL as local tools usable by the orchestration layer.

#### Scenario: Start tool returns handoff metadata
- **WHEN** `browser_session_start` is called with a task
- **THEN** the tool returns at least `session_id`, `status`, and `novnc_url`

#### Scenario: Poll and control tools
- **WHEN** `browser_session_status` and `browser_session_control` are called with a valid session id
- **THEN** the tool returns the updated session snapshot without requiring websocket coupling

#### Scenario: Result tool
- **WHEN** `browser_session_result` is called after completion
- **THEN** the tool returns final result or error payload for that session

### Requirement: Legacy Browser-Use/Web-Search Decommission
The system SHALL not expose the legacy `ws/browser-use` chain or rely on deprecated web-search test paths.

#### Scenario: Legacy websocket endpoint removed
- **WHEN** the application starts
- **THEN** the old browser-use websocket endpoint is absent from the active API surface

#### Scenario: Legacy web-search test paths removed
- **WHEN** running the maintained test suite
- **THEN** tests do not import the removed `tool/local/web_search.py` path

### Requirement: Containerized Browser HITL Stack
The system SHALL provide containerized deployment assets to run Browser HITL API and noVNC in one stack.

#### Scenario: Docker compose startup
- **WHEN** a user runs `docker compose up --build`
- **THEN** the service exposes API and docs on port `8000` and noVNC on port `6080`

#### Scenario: Container command wiring
- **WHEN** the container starts
- **THEN** it launches Xvfb, x11vnc, websockify, and the unified API app entrypoint
