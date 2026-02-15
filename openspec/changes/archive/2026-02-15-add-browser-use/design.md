## Context
We want to run browser automation via `browser_use` and return structured JSON outputs that can be validated and consumed by other parts of the system.

## Goals / Non-Goals
- Goals:
  - Provide a single service wrapper to run browser tasks.
  - Support structured output via a declared schema.
  - Centralize configuration in `.env`.
- Non-Goals:
  - Implement UI or orchestration workflows beyond a single task call.
  - Build a full retry/orchestration engine outside `browser_use`.

## Decisions
- Use `browser_use.llm.models.ChatOpenAI` (not LangChain `ChatOpenAI`) to satisfy `browser_use`'s `BaseChatModel` protocol.
- Expose a simple async API: `run_task(task, schema=...) -> dict`.
- Provide a schema helper in `util/` to build `output_model_schema` from Pydantic models.

## Risks / Trade-offs
- `browser_use` requires Playwright browsers installed; local/CI environments must provision them.
- Headless mode and timeouts may need tuning per environment.

## Migration Plan
- Add configuration keys to `.env` and `.env.example`.
- Add service wrapper and tests.

## Open Questions
- None.
