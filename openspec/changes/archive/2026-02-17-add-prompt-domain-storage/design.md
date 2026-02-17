# Design: Prompt Domain Storage (Redesign)

## Decisions
- Use **SQLAlchemy 2.x** declarative ORM with explicit sessions.
- Use **PyMySQL** as the MySQL driver.
- Organize DAO files by table name under `dao/`.
- Keep SQL DDL in `sql/` for manual initialization or migration tooling.

## Schema Notes

### agent_domains
- `domain_id`: 稳定的业务标识（如 `finance`、`it_support`）
- `domain_name`: 展示名
- `description`: 领域说明（可空）
- `routing_config`: 路由/检索配置 JSON（可空）
- `default_prompt_version`: 默认 prompt 版本（可空）
- `is_active`: 是否启用
- `priority`: 领域优先级
- `created_at` / `updated_at`: 记录时间

### prompt_templates
- `domain_id`: 外键，指向 `agent_domains.domain_id`
- `version`: 语义版本（如 `v1.2.0`），同域唯一
- `template_name`: 模板名（默认 `default`）
- `status`: `draft` / `active` / `deprecated`
- `is_default`: 是否默认模板
- `system_prompt` / `user_template`: 核心模板字段
- `config_json`: 运行参数（JSON）
- `created_at` / `updated_at`: 记录时间
