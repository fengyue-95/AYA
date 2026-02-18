## ADDED Requirements
### Requirement: LangChain embeddings integration
The system SHALL generate embeddings using LangChain Embeddings interfaces, supporting OpenAI-compatible and Ollama backends based on environment configuration.

#### Scenario: Use OpenAI embeddings
- **WHEN** the embedding provider is configured as OpenAI
- **THEN** embeddings are generated via LangChain OpenAI embeddings adapter

#### Scenario: Use Ollama embeddings
- **WHEN** the embedding provider is configured as Ollama
- **THEN** embeddings are generated via LangChain Ollama embeddings adapter

### Requirement: MCP async pooling
The system SHALL execute MCP tool calls through an asynchronous pool that reuses client connections/processes and enforces concurrency limits per server.

#### Scenario: Reuse MCP stdio process
- **WHEN** multiple tool calls target the same stdio MCP server
- **THEN** the pool reuses existing processes instead of spawning new ones

#### Scenario: Enforce concurrency limits
- **WHEN** concurrent tool calls exceed the configured pool limit
- **THEN** excess calls are queued or rejected according to pool policy

### Requirement: Observability for embeddings and MCP calls
The system SHALL emit tracing/logging metadata for embeddings and MCP tool calls that include the current session context.

#### Scenario: Trace embedding request
- **WHEN** an embedding is generated
- **THEN** the trace includes provider, model, and session_id
