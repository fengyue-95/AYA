# Change: Add tools and MCP servers to prompt templates

## Why
Prompt templates need explicit metadata to control which tools and MCP servers are allowed per domain.

## What Changes
- Add `tools` and `mcp_servers` fields to `prompt_templates` for allowed tool/server lists.
- Update ORM/DAO to support reading and writing the new fields.
- Update SQL DDL and seed statements to include the new columns.

## Impact
- Affected specs: prompt-storage (updated)
- Affected code: `sql/`, `dao/`, and any prompt assembly code using `PromptTemplate`
