## 1. Planning & Design
- [x] 1.1 Review current embedding provider flow and MCP stdio lifecycle
- [x] 1.2 Define LangChain embedding provider mapping (OpenAI/Ollama/其他)
- [x] 1.3 Define MCP async pooling strategy (pool size, reuse policy, timeout)

## 2. Embeddings Migration
- [x] 2.1 Implement LangChain embeddings factory (config-driven)
- [x] 2.2 Replace existing embedding provider usage with LangChain embeddings
- [x] 2.3 Ensure fallbacks and error handling remain consistent

## 3. MCP Async Pooling
- [x] 3.1 Introduce async MCP client pool (stdio + SSE)
- [x] 3.2 Add concurrency limits and reuse policy
- [x] 3.3 Integrate pooling into tool execution path

## 4. Observability & Metrics
- [x] 4.1 Add logging for pool lifecycle and queue latency
- [x] 4.2 Ensure Langfuse traces include embeddings + MCP tool spans

## 5. Tests
- [x] 5.1 Unit tests for embedding factory mapping
- [x] 5.2 Unit tests for async pool acquire/release behavior
- [x] 5.3 Integration test for pooled MCP tool call

## 6. Documentation
- [x] 6.1 Update spec deltas and any relevant docs
