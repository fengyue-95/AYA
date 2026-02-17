# chat-routing-storage Specification

## Purpose
TBD - created by archiving change add-chat-routing-storage. Update Purpose after archive.
## Requirements
### Requirement: Dual-track chat storage
The system SHALL store semantic vectors and message history in separate Redis structures.

#### Scenario: Store semantic vector
- **WHEN** a user input is processed
- **THEN** the session state hash is updated with `last_v` and `last_ts`

#### Scenario: Store message history
- **WHEN** a user input is processed
- **THEN** the message is appended to `agent:session:{session_id}:history` and trimmed to the configured window size

### Requirement: Semantic pull routing integration
The system SHALL compute a routing decision using the semantic pull router before updating session state.

#### Scenario: Inertia threshold hit
- **GIVEN** a session vector exists
- **WHEN** inertia is above the configured threshold
- **THEN** the router returns a session-cache decision

### Requirement: Vector encoding
The system SHALL store vectors as float32 bytes to minimize memory.

#### Scenario: Encode/Decode vector
- **WHEN** a vector is stored and retrieved
- **THEN** the decoded vector matches the original shape and values within float32 precision

### Requirement: Embedding provider integration
The system SHALL use a real embedding provider to generate current input vectors, with a safe fallback if the provider fails.

#### Scenario: Provider failure fallback
- **GIVEN** the embedding provider is unavailable
- **WHEN** an input is processed
- **THEN** the system falls back to a lightweight hashing vector

### Requirement: Vector DB global match
The system SHALL query the vector database for the top global match to populate `global_match` when available.

#### Scenario: Global match found
- **GIVEN** the vector DB returns a top result
- **WHEN** routing is computed
- **THEN** the router receives `global_match` with score and domain id

### Requirement: Session metadata persistence
The system SHALL persist `turn_count` and `last_route` in the session state hash.

#### Scenario: Update session metadata
- **WHEN** a user input is processed
- **THEN** `turn_count` increments and `last_route` is updated in `agent:session:{session_id}:state`

### Requirement: Session TTL
The system SHALL apply TTL to session state and history keys based on configuration.

#### Scenario: Apply session TTL
- **WHEN** a session state is written
- **THEN** the key is set to expire according to `CHAT_SESSION_TTL`

