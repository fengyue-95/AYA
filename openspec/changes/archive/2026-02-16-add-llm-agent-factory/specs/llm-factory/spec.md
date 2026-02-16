## ADDED Requirements

### Requirement: Agent Factory
The system SHALL provide a factory API to create LLM agent instances by provider name.

#### Scenario: Create by name
- **WHEN** a caller requests an agent by provider name
- **THEN** the factory returns the corresponding agent instance configured with defaults

### Requirement: Pluggable Providers
The system SHALL allow registering new providers without modifying existing agent implementations.

#### Scenario: Register new provider
- **WHEN** a new provider is registered with the factory
- **THEN** subsequent factory calls can create that provider’s agent
