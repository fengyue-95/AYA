## 1. Spec & API Shape
- [x] 1.1 Define the request and response contract for the tool summary debug API
- [x] 1.2 Confirm the endpoint returns local, MCP, and merged tool summaries

## 2. Implementation
- [x] 2.1 Add request/response models for tool summary debugging
- [x] 2.2 Add the API endpoint under the existing MCP router
- [x] 2.3 Reuse `build_langchain_toolset()` and tool summary extraction helpers

## 3. Tests
- [x] 3.1 Add API test for the tool summary endpoint
- [x] 3.2 Verify required/optional parameters and descriptions are returned

## 4. Validation
- [x] 4.1 Run `openspec validate add-tool-summary-debug-api --strict --no-interactive`
- [x] 4.2 Run targeted API and tool loader tests
