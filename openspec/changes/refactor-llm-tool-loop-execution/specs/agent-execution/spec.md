## ADDED Requirements
### Requirement: Manual LLM Tool Execution Loop
The system SHALL execute chat generation through a bounded `llm.invoke` loop instead of delegating tool orchestration to `create_agent` or `AgentExecutor`.

#### Scenario: Generate a response without tools
- **WHEN** `generate_answer_with_tools()` is called with an empty tool list
- **THEN** the system invokes the base chat model with the system and user messages
- **AND** returns the assistant text when the model does not request any tool call

#### Scenario: Generate a response with tool calls
- **WHEN** the model returns one or more tool calls for the current turn
- **THEN** the system executes the requested tools in returned order
- **AND** appends each result as a `ToolMessage`
- **AND** invokes the model again with the expanded message history until a terminal assistant reply is produced or limits are reached

### Requirement: Retryable Tool Error Feedback
The system SHALL convert retryable tool-side failures into structured error feedback that is appended to the conversation before the next model round.

#### Scenario: Tool execution raises an exception
- **WHEN** a requested tool raises an exception during execution
- **THEN** the system appends a `ToolMessage` with `status="error"` for the originating `tool_call_id`
- **AND** includes a concise error description in the tool message content
- **AND** allows the model to retry within the configured round limit

#### Scenario: Tool name or arguments are invalid
- **WHEN** the model requests a tool that is missing or provides invalid arguments for a known tool
- **THEN** the system appends a `ToolMessage` with `status="error"`
- **AND** the message content identifies the invalid tool name or argument issue
- **AND** the system continues the loop instead of failing immediately

### Requirement: Bounded Model Invocation Retry
The system SHALL apply bounded local retries for direct `llm.invoke` failures and SHALL not enter an unbounded execution loop.

#### Scenario: Direct model invocation raises a transient exception
- **WHEN** `llm.invoke` raises an exception before a valid assistant message is produced
- **THEN** the system retries the invoke call up to the configured retry limit using the same conversation state

#### Scenario: Retry limits are exhausted
- **WHEN** model invocation retries or overall round limits are exhausted before a terminal assistant reply is produced
- **THEN** the system returns an empty string to preserve caller compatibility

### Requirement: Session-Aware Observability
The system SHALL preserve callback-based observability and session correlation for each model round and tool execution.

#### Scenario: Trace a multi-round tool workflow
- **WHEN** a request triggers one or more model rounds and tool executions
- **THEN** each `llm.invoke` call and tool execution carries the current `session_id` and callback context
