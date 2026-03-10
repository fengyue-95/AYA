## 1. Spec & Contract
- [x] 1.1 Define the streaming assistant greeting event contract and ordering
- [x] 1.2 Define small-model polish fallback behavior for the greeting text

## 2. Backend
- [x] 2.1 Add a greeting text builder that generates a short reassurance message from the latest user request
- [x] 2.2 Emit incremental greeting events before planning/execution events are sent to the frontend
- [x] 2.3 Keep replay/persistence compatibility for the new streaming greeting events

## 3. Frontend
- [x] 3.1 Render the greeting as an incrementally updated assistant bubble
- [x] 3.2 Stop greeting streaming cleanly and preserve the bubble when the final answer arrives

## 4. Tests & Validation
- [x] 4.1 Add backend tests for greeting event ordering and fallback behavior
- [x] 4.2 Add or extend frontend logic tests for incremental assistant rendering if test coverage exists
- [x] 4.3 Run `openspec validate add-streaming-reassurance-greeting --strict --no-interactive`
- [x] 4.4 Run targeted WebSocket and LLM polish tests
