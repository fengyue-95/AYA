# Domain Knowledge Seeding

This document explains how to seed the domain knowledge dataset into Qdrant.

## Data
- File: /Users/fengyue/PycharmProjects/AYA/backend/scripts/domain_docs.jsonl
- Format: JSON Lines, each record contains `domain_id`, `title`, `text`, `source`.

## Env
- `QDRANT_URL` (required)
- `QDRANT_DOMAIN_COLLECTION` (default: `domain_knowledge`)
- `QDRANT_COLLECTION` (legacy fallback alias)
- `QDRANT_DISTANCE` (default: `Cosine`)
- `QDRANT_VECTOR_NAME` (optional, named vector)

Embedding provider (Ollama only):
- `OLLAMA_EMBED_BASE_URL` (required)
- `OLLAMA_EMBED_MODEL` (default: `nomic-embed-text:latest`)

## Run
```bash
python /Users/fengyue/PycharmProjects/AYA/backend/scripts/seed_domain_knowledge.py
```

Options:
- `--domain finance` only seed a single domain
- `--limit 50` seed the first N docs
- `--dry-run` print stats without writing
