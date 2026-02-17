# prompt-storage Specification

## Purpose
TBD - created by archiving change add-prompt-domain-storage. Update Purpose after archive.
## Requirements
### Requirement: Store agent domains
The system SHALL persist agent domain metadata with the following fields:
- `id` (auto-increment primary key)
- `domain_id` (unique business identifier)
- `domain_name`
- `description`
- `routing_config`
- `default_prompt_version`
- `is_active`
- `priority`
- `created_at`
- `updated_at`

#### Scenario: Create a domain
- **WHEN** a new domain with a unique `domain_id` is created
- **THEN** the domain is persisted and retrievable by `domain_id`

#### Scenario: Prevent duplicate domain identifiers
- **WHEN** a domain is created with an existing `domain_id`
- **THEN** the operation fails with a uniqueness error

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

### Requirement: DAO CRUD and batch queries
The system SHALL provide DAO operations for CRUD and batch queries on both tables.

#### Scenario: Batch query domains
- **WHEN** a batch query is performed by a list of `domain_id` values
- **THEN** all matching domain records are returned

#### Scenario: Batch query templates
- **WHEN** a batch query is performed by a list of `domain_id` values
- **THEN** all matching templates are returned

