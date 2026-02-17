# Design: Query Compression Algorithms

## File Layout
- `algorithm/query_rewrite_llm.py`
- `algorithm/query_rewrite_keyword.py`
- `test/algorithm/query_rewrite_llm_test.py`
- `test/algorithm/query_rewrite_keyword_test.py`

## Interfaces
### LLM Rewrite
- Inputs: `norm_input`, `history_snapshot`, optional `domain_hint`, and a `rewriter` callable
- Output: `RewriteResult` with `standalone_query` and `strategy="llm"`
- Constraints: must not answer the question; must return a concise query string
- Few-shot prompt is provided by the caller and passed through

### Keyword Injection
- Inputs: `norm_input`, `domain_hint`
- Output: `RewriteResult` with `standalone_query` and `strategy="keyword"`
- Behavior: `standalone_query = f"{domain_hint} {norm_input}"` with trimming

## Determinism
- Algorithms are deterministic given inputs and rewriter output.
- LLM rewrite module does not call external services directly; it accepts a callable to enable testing.
