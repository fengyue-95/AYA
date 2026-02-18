# prompt-storage Specification (Delta)

## ADDED Requirements
### Requirement: Load tools from prompt template metadata
The system SHALL build the per-request tool set using `prompt_templates.tools` and `prompt_templates.mcp_servers`.

#### Scenario: Load local tools for a template
- **GIVEN** a prompt template with `tools=["file_io","email_send"]`
- **WHEN** a chat request uses that template
- **THEN** the tool loader returns those local tools for the request

#### Scenario: Load MCP tools for a template
- **GIVEN** a prompt template with `mcp_servers=["crm"]`
- **WHEN** a chat request uses that template
- **THEN** the tool loader fetches tools from the `crm` MCP server and filters by allowlist

#### Scenario: Missing tools are skipped
- **GIVEN** a template references a tool or MCP server that does not exist
- **WHEN** the tool set is built
- **THEN** the missing entries are skipped and the request continues without failing
