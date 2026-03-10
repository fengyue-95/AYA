## 1. Spec & Design
- [x] 1.1 Review and approve the manual `llm.invoke` loop design
- [x] 1.2 Confirm retry semantics for tool errors versus model invocation errors

## 2. Execution Loop Refactor
- [x] 2.1 Replace `create_agent(...).invoke(...)` with `llm.bind_tools(...)` plus a manual invoke loop
- [x] 2.2 Build initial message history from `system_prompt` and `user_prompt`
- [x] 2.3 Detect terminal assistant replies from `AIMessage` content
- [x] 2.4 Detect `tool_calls` from `AIMessage` and feed results back as `ToolMessage`

## 3. Retry & Error Handling
- [x] 3.1 Convert unknown tools, arg validation failures, and tool runtime errors into retryable error `ToolMessage`s
- [x] 3.2 Add bounded local retries for direct `llm.invoke` exceptions
- [x] 3.3 Preserve empty-string fallback after retry exhaustion for caller compatibility

## 4. Compatibility
- [x] 4.1 Keep `generate_answer()` and `generate_answer_with_tools()` signatures unchanged
- [x] 4.2 Verify Manus planner and step runner still work with the new execution loop

## 5. Tests
- [x] 5.1 Add unit test for plain no-tool terminal response
- [x] 5.2 Add unit test for one successful tool call followed by a final answer
- [x] 5.3 Add unit test for tool failure feedback followed by model retry
- [x] 5.4 Add unit test for unknown tool name / malformed tool args
- [x] 5.5 Add unit test for bounded `llm.invoke` retry exhaustion

## 6. Validation
- [x] 6.1 Run `openspec validate refactor-llm-tool-loop-execution --strict --no-interactive`
- [x] 6.2 Run targeted Python tests for `service/chat/llm_generation.py`
