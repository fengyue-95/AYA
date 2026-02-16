# Change: Add LLM Agent Factory

## Why
We now have multiple LLM agent implementations. A factory will provide a single, pluggable entrypoint to create agents consistently and support future providers.

## What Changes
- Add an LLM agent factory under `llm/` that instantiates agents by provider name.
- Support configuration via environment variables and allow overrides.
- Document how to register new agents (pluggable approach).

## Impact
- Affected code: `llm/` module.
- New spec: `llm-factory` capability.
