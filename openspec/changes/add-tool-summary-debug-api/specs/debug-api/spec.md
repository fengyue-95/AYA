## ADDED Requirements
### Requirement: Tool Summary Debug Endpoint
The system SHALL provide a debug API endpoint that returns structured tool summaries for a requested combination of local tool names and MCP server IDs.

#### Scenario: Return merged tool summaries for a debug request
- **WHEN** a caller submits a tool summary debug request with `tool_names` and `mcp_servers`
- **THEN** the system builds the corresponding LangChain toolset
- **AND** returns separate `local_tools`, `mcp_tools`, and `all_tools` summary lists

### Requirement: Tool Summary Fields
The debug API SHALL return each tool's name, description, required parameters, optional parameters, parameter descriptions, and input schema.

#### Scenario: Return parameter detail for a local tool
- **WHEN** a requested local tool defines an input schema
- **THEN** the response includes `required_params`, `optional_params`, `parameters`, and `input_schema`

#### Scenario: Return parameter detail for an MCP tool
- **WHEN** a requested MCP tool exposes an args schema
- **THEN** the response includes the same parameter detail fields for that tool
