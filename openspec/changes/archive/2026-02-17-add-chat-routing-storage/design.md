# Design: Chat routing storage (dual track)

## Storage Tracks

### Semantic Track (Vector Buffer)
- Redis Hash: `agent:session:{session_id}:state`
- Fields:
  - `current_domain`
  - `last_v` (binary float32 bytes)
  - `last_ts`
  - `turn_count`
  - `last_route`
- TTL: `CHAT_SESSION_TTL` (default 1800s)

### Memory Track (Message History)
- Redis List: `agent:session:{session_id}:history`
- Payload: JSON `{role, content}`
- Window: LTRIM 0..N-1
- TTL: `CHAT_HISTORY_TTL` (optional, defaults to session TTL)

## Flow (per request)
1. Normalize input
2. Compute embedding via provider (current_v)
3. Read session state (last_v, current_domain)
4. Search vector DB for global_match (top1)
5. Compute routing decision (semantic pull)
6. Update session state (last_v / current_domain / ts / turn_count / last_route)
7. Append message to history list
8. Return response

## Vector Storage
- Use float32 bytes for `last_v` to minimize memory and bandwidth.
- Optional semantic decay: `V_new = V_current * 0.7 + V_last * 0.3`

## Embedding Provider
- Default provider: OpenAI-compatible API (base_url + api_key + model)
- Fallback: hashing vector if provider fails

## Vector Search
- Default vector DB: Qdrant HTTP search (top1)
- Domain field name configurable (e.g., `domain_id`)

## Config Defaults
- `CHAT_SESSION_TTL`: 1800s
- `CHAT_HISTORY_TTL`: fallback to `CHAT_SESSION_TTL`
- `CHAT_HISTORY_MAX`: 10
- `CHAT_DECAY_CURRENT`: 0.7
- `CHAT_DECAY_PREV`: 0.3
- `CHAT_EMBEDDING_PROVIDER`: optional (`ollama` or `openai`)
- `OLLAMA_EMBED_MODEL`: `nomic-embed-text:latest`
- `OPENAI_EMBEDDING_MODEL`: `text-embedding-3-small`
- `QDRANT_DOMAIN_FIELD`: `domain_id`
- `RouterConfig`: inertia 0.82 / offset 0.90 / global confidence 0.95

## Failure Modes
- Redis unavailable: skip caching, still return response
- Embedding service unavailable: fall back to hashing vector
- Vector DB unavailable: skip global_match and use router fallback
