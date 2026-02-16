# Change: Add MySQL-backed prompt domain storage

## Why
The project needs persistent storage for agent domains and prompt templates to support CRUD operations and batch queries.

## What Changes
- Add a MySQL schema for `agent_domains` and `prompt_templates`.
- Add ORM models and DAO layer for CRUD and batch query operations.
- Add MySQL connection/config wiring for the DAO layer.
- Add SQL migration scripts under `sql/`.

## Impact
- Affected specs: prompt-storage (new)
- Affected code: `sql/`, `dao/`, configuration, dependencies (`SQLAlchemy`, `PyMySQL`)
