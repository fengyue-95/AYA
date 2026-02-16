# Design: Semantic Pull Intent Router

## Overview
The router computes a decision between global intent cache and session context cache using two similarity signals:
- **Inertia (s_inertia)**: similarity between current input and session context vector.
- **Offset (s_offset)**: similarity between current input and the best global vector match.

## Inputs
- `session_id`
- `norm_input`
- `current_vector`
- `session_vector` (optional)
- `global_top_match` (optional)
- thresholds: `inertia_threshold`, `offset_threshold`, `global_confidence_threshold`

## Outputs
- `route_type`: `GLOBAL_CACHE | SESSION_CACHE | LLM_ARBITER | NO_CACHE`
- `cache_key`: global or session key if applicable
- `reason`: decision path identifier

## Decision Order
1. Short input shortcut → `SESSION_CACHE`
2. Strong global cache hit → `GLOBAL_CACHE`
3. Inertia >= threshold → `SESSION_CACHE`
4. Offset >= threshold → `GLOBAL_CACHE`
5. Inertia >= Offset → `SESSION_CACHE`
6. Fallback → `LLM_ARBITER`

## Failure Modes
- Redis unavailable → skip cache hits, proceed to vector/LLM
- Vector service unavailable → skip vector steps, use fallback
