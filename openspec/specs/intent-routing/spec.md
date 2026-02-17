# intent-routing Specification

## Purpose
TBD - created by archiving change add-semantic-pull-router. Update Purpose after archive.
## Requirements
### Requirement: Semantic pull routing decision
The system SHALL compute a routing decision for each normalized user input using semantic pull signals (inertia and offset).

#### Scenario: Strong session inertia
- **GIVEN** a session context vector exists
- **WHEN** the inertia score is at or above the configured inertia threshold
- **THEN** the router returns `SESSION_CACHE` with the session cache key

#### Scenario: Strong global offset
- **GIVEN** a global vector top match exists
- **WHEN** the offset score is at or above the configured offset threshold
- **THEN** the router returns `GLOBAL_CACHE` with the global cache key

### Requirement: Short input shortcut
The system SHALL treat short inputs (configured length threshold) as session continuations and return a session cache decision.

#### Scenario: Short input is a follow-up
- **GIVEN** the input length is below the shortcut threshold
- **WHEN** a session id is provided
- **THEN** the router returns `SESSION_CACHE`

### Requirement: Cache key conventions
The system SHALL generate cache keys using the standard key formats.

#### Scenario: Global cache key
- **WHEN** routing to global cache
- **THEN** the key format is `agent:router:global:{md5(norm_input)}`

#### Scenario: Session cache key
- **WHEN** routing to session cache
- **THEN** the key format is `agent:router:session:{session_id}`

### Requirement: Fallback when signals are inconclusive
The system SHALL provide a fallback decision when neither inertia nor offset thresholds are met.

#### Scenario: No signal dominates
- **GIVEN** no threshold conditions are met
- **WHEN** inertia score is lower than offset score
- **THEN** the router returns `GLOBAL_CACHE` or `LLM_ARBITER` based on configuration

