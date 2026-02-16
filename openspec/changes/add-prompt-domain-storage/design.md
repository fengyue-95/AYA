# Design: Prompt Domain Storage

## Decisions
- Use **SQLAlchemy 2.x** declarative ORM with explicit sessions.
- Use **PyMySQL** as the MySQL driver.
- Organize DAO files by table name under `dao/`.
- Keep SQL DDL in `sql/` for manual initialization or migration tooling.

## Schema Notes
- `agent_domains.domain_id` is a stable, unique business key (e.g. `finance`, `it_support`).
- `prompt_templates.domain_id` is a foreign key to `agent_domains.domain_id`.
- `prompt_templates.version` is a semantic string (e.g. `v1.2.0`) and is unique per `domain_id`.
- `config_json` is stored as JSON and mapped to a Python `dict`.
