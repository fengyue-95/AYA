# Change: Add semantic pull intent router

## Why
The system needs a fast, deterministic way to decide whether a normalized input should use global cache or session cache. The semantic pull algorithm provides this decision without relying on LLM inference for every request.

## What Changes
- Add a semantic pull routing module under `algorithm/` with a stable decision API.
- Define routing inputs/outputs and thresholds for inertia/offset decisions.
- Provide cache key conventions for global and session routing.
- Document fallback behavior when cache/vector services are unavailable.

## Impact
- Affected specs: intent-routing (new)
- Affected code: `algorithm/` (new module); no wiring changes in this proposal
