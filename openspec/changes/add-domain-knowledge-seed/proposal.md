# Change: Seed domain knowledge vectors

## Why
We need realistic domain knowledge documents to validate retrieval and prompt assembly per domain.

## What Changes
- Add a domain knowledge JSONL dataset (8 domains × 100 documents).
- Add a seeding script to embed and upsert the dataset into Qdrant `domain_knowledge`.
- Make seeding configurable via env vars and safe to re-run.

## Impact
- Affected specs: intent-routing (update)
- Affected code: new data file and seeding script
