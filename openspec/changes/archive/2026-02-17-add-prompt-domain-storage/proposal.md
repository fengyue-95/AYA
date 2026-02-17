# Change: Redesign MySQL prompt domain storage

## Why
The project needs a richer, future-proof schema for agent domains and prompt templates to support routing, default selection, and prompt lifecycle management.

## What Changes
- Redesign the `agent_domains` table to include description, routing config, default prompt version, and timestamps.
- Redesign the `prompt_templates` table to include template name, status/default flags, and timestamps.
- Update ORM models and DAO methods to match the new schema.
- Update SQL DDL under `sql/` and adjust MySQL tests accordingly.

## Impact
- Affected specs: prompt-storage (updated)
- Affected code: `sql/`, `dao/`, and MySQL tests under `test/mysql`
