# Change: Add chat routing storage with semantic pull

## Why
The chat pipeline needs a dual-track storage strategy to support fast semantic pull routing (vector buffer) and prompt assembly (message history) without cross-contamination or performance regressions.

## What Changes
- Add a storage and routing flow in `service/chat/chat.py` that persists semantic vectors and message history separately.
- Integrate a real embedding provider to replace the placeholder hashing vector.
- Integrate vector search for global match (`global_match`) lookup.
- Define Redis key conventions for session state and history, including TTL.
- Persist routing metadata (`turn_count`, `last_route`) in session state.
- Provide encoding/decoding utilities for vector bytes and optional semantic decay.
- Add unit-level tests for vector encoding/decay and routing decisions.

## Impact
- Affected specs: chat-routing-storage (new)
- Affected code: `service/chat/chat.py`, `redis/` utilities (if needed), `algorithm/semantic_pull_router.py` usage
