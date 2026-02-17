# Domain Knowledge Seeding

This document explains how to seed the domain knowledge dataset into Qdrant.

## Data
- File: /Users/fengyue/PycharmProjects/AYA/data/domain_docs.jsonl
- Format: JSON Lines, each record contains `domain_id`, `title`, `text`, `source`.

## Env
- `QDRANT_URL` (required)
- `QDRANT_COLLECTION` (default: `domain_knowledge`)
- `QDRANT_DISTANCE` (default: `Cosine`)
- `QDRANT_VECTOR_NAME` (optional, named vector)

Embedding provider (uses existing config):
- `CHAT_EMBEDDING_PROVIDER=ollama|openai`
- `OLLAMA_EMBED_BASE_URL` / `OLLAMA_EMBED_MODEL`
- `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL`
- `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_EMBEDDING_MODEL`

## Run
```bash
python /Users/fengyue/PycharmProjects/AYA/tool/seed_domain_knowledge.py
```

Options:
- `--domain finance` only seed a single domain
- `--limit 50` seed the first N docs
- `--dry-run` print stats without writing
