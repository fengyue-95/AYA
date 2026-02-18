## 1. Planning & Design
- [x] 1.1 Review current tool loading, MCP config, and LLM execution flow
- [x] 1.2 Define LangChain tool aggregation strategy (local tools + MCP tools)
- [x] 1.3 Define LangChain Agent execution contract (inputs, outputs, token usage, errors)

## 2. Tool Layer Migration
- [x] 2.1 Implement LangChain MCP tool loader via `MultiServerMCPClient`
- [x] 2.2 Convert local tools to `StructuredTool` (retain metadata)
- [x] 2.3 Merge MCP + local tools into a single LangChain tool list

## 3. Agent Execution Migration
- [x] 3.1 Replace OpenAI tool-calling path with LangChain Agent execution
- [x] 3.2 Keep existing prompt assembly and RAG augmentation inputs
- [x] 3.3 Ensure assistant reply extraction and error handling

## 4. Observability
- [x] 4.1 Wire Langfuse callbacks into AgentExecutor
- [x] 4.2 Preserve session_id for trace correlation
- [x] 4.3 Capture tool call metadata for decision_meta or logs

## 5. Tests
- [x] 5.1 Unit tests for MCP tool loading (LangChain adapters)
- [x] 5.2 Unit tests for local tool conversion to StructuredTool
- [x] 5.3 Integration test: Agent execution with at least one tool

## 6. Documentation
- [x] 6.1 Update spec deltas and any relevant docs
