## MODIFIED Requirements

### Requirement: Store prompt templates
The system SHALL persist prompt templates with the following fields:
- `id` (auto-increment primary key)
- `domain_id` (foreign key to `agent_domains.domain_id`)
- `version` (string)
- `template_name`
- `status`
- `is_default`
- `system_prompt`
- `user_template`
- `tools` (JSON array of tool identifiers; nullable)
- `mcp_servers` (JSON array of MCP server identifiers; nullable)
- `config_json`
- `created_at`
- `updated_at`

#### Scenario: Create a prompt template with tool metadata
- **WHEN** a prompt template is created with `tools` and `mcp_servers`
- **THEN** those fields are persisted and retrievable
