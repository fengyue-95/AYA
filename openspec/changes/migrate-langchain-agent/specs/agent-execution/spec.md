## ADDED Requirements
### Requirement: LangChain tool aggregation
The system SHALL aggregate LangChain-compatible tools by loading MCP tools via `MultiServerMCPClient` and converting local tools into `StructuredTool` instances based on `prompt_templates.tools` and `prompt_templates.mcp_servers`.

#### Scenario: Build tool list for a chat request
- **WHEN** a chat request resolves a prompt template containing `tools` and `mcp_servers`
- **THEN** the system returns a merged LangChain tool list containing both local and MCP tools

### Requirement: LangChain agent execution
The system SHALL execute chat generation using a LangChain Agent and `AgentExecutor`, providing the assembled system/user prompt and the merged tool list.

#### Scenario: Generate a response with tools available
- **WHEN** tools are available for the request
- **THEN** the AgentExecutor is invoked with the tool list and produces the assistant reply

#### Scenario: Generate a response with no tools available
- **WHEN** no tools are available for the request
- **THEN** the AgentExecutor still produces a valid assistant reply without tool calls

### Requirement: LangChain observability
The system SHALL attach Langfuse callbacks to the Agent execution and associate traces with the current `session_id`.

#### Scenario: Trace a tool call
- **WHEN** the Agent invokes a tool
- **THEN** the tool call and its result are recorded in Langfuse with the request session context
