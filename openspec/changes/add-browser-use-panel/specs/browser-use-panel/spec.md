## ADDED Requirements

### Requirement: Right-Side Live Panel
The system SHALL provide a right-side UI panel that displays the browser-use execution process, including a live visual feed and step timeline.

#### Scenario: View live browser execution
- **WHEN** a browser-use task is running
- **THEN** the panel shows live frames and a chronological list of steps

### Requirement: WebSocket Updates
The system SHALL stream browser-use step events and frame updates via WebSocket in structured JSON payloads.

#### Scenario: Receive updates
- **WHEN** the backend emits step or frame data
- **THEN** the frontend updates the panel without page refresh
