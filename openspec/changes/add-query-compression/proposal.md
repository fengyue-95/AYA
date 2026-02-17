# Change: Add query compression algorithms

## Why
Fragmentary follow-ups like “那这个呢？” or “多少钱？” cannot be retrieved accurately from the vector store without rewriting. We need reusable algorithms for query compression that are deterministic and testable.

## What Changes
- Add two query-compression algorithms under `algorithm/`:
  - LLM dynamic rewriting (few-shot prompt input, returns standalone query)
  - Keyword injection (domain keyword + user input)
- Add unit tests under `test/algorithm/` for both algorithms.

## Impact
- Affected specs: intent-routing (update)
- Affected code: `algorithm/`, `test/`
