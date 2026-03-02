## 1. Implementation
- [x] 1.1 Remove legacy browser-use/web-search code paths and stale tests
- [x] 1.2 Add browser HITL runtime service for session lifecycle management
- [x] 1.3 Add browser HITL API routes (`start/status/control/result/events/config`)
- [x] 1.4 Add local tools (`browser_session_start/status/control/result`) and register via tool loader
- [x] 1.5 Switch app entrypoint/start script/docs/env to new browser HITL architecture
- [x] 1.6 Add Docker delivery (`Dockerfile`, `.dockerignore`, `docker-compose.yml`) for API + noVNC stack

## 2. Tests
- [x] 2.1 Add unit tests for browser HITL manager state transitions
- [x] 2.2 Add unit tests for browser HITL local tool handlers
- [x] 2.3 Update or remove tests that assert legacy browser-use/web_search behavior
- [x] 2.4 Validate container configuration syntax and startup command wiring
