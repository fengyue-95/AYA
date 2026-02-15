## ADDED Requirements

### Requirement: Browser Task Execution Service
The system SHALL provide a service wrapper that executes a `browser_use` task and returns a structured JSON result.

#### Scenario: Execute a structured extraction task
- **WHEN** a caller provides a task string and a schema
- **THEN** the service returns a JSON object conforming to the schema

### Requirement: Browser-Use Configuration
The system SHALL read browser-use configuration (model, base URL, headless mode, timeout) from environment variables.

#### Scenario: Use environment configuration
- **WHEN** environment variables are set
- **THEN** the service uses those values to initialize the browser agent and LLM
