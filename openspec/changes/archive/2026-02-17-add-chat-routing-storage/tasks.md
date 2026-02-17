## 1. Implementation
- [x] Integrate semantic pull routing into `service/chat/chat.py`
- [x] Add dual-track Redis storage for session state and message history
- [x] Implement vector encode/decode + optional decay
- [x] Wire Redis clients for string/binary operations
- [x] Integrate real embedding provider (OpenAI-compatible)
- [x] Integrate vector DB search for global_match (Qdrant)
- [x] Add TTL + `turn_count` + `last_route` persistence

## 2. Validation
- [x] Verify cache keys and field names match design
- [x] Document config defaults and thresholds
- [x] Add unit-level tests for vector encoding/decay and routing decisions
