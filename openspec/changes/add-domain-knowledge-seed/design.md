# Design: Domain Knowledge Seeding

## Decisions
- Store knowledge docs in a JSONL file with `domain_id` and `text` fields.
- Use deterministic UUIDs for Qdrant point IDs derived from `domain_id` + `text`.
- Default Qdrant collection: `domain_knowledge`.
