## Context
- Add login, register, and invite-code-gated registration to AYA.

## Goals / Non-Goals
- Goals:
  - Require login before chat UI bootstraps
  - Support mobile login and invite-code-gated registration
  - Keep the existing single-page frontend shell
  - Keep current chat/session storage behavior while switching to real users
- Non-Goals:
  - SMS or email verification
  - password reset flows
  - invite-code management UI
  - full frontend route refactor

## Decisions
- Decision: Use `HttpOnly` cookie-backed auth instead of localStorage JWT.
  - Alternatives considered:
    - localStorage JWT: simpler for detached SPA clients, but less safe for this app and unnecessary here
    - server-side session store: valid, but signed cookie payload is sufficient for the current scope
- Decision: Keep `chat_sessions.user_id` and `chat_run_tasks.user_id` fields, but switch them to real `users.id`.
  - Alternatives considered:
    - full schema rename: cleaner, but higher migration cost for no immediate gain
- Decision: Keep the frontend as one Vue shell with an auth gate instead of introducing `vue-router`.
  - Alternatives considered:
    - multi-route auth pages: cleaner long-term, but larger change than this scope needs

## Risks / Trade-offs
- Existing APIs currently trust request `user_id`; each authenticated boundary must be updated carefully to avoid regressions.
- WebSocket auth has to derive identity from cookies during handshake; leaving any path on request-provided `user_id` would undermine the auth boundary.
- Invite-code usage must be transactional and row-locked to avoid over-consuming `max_uses`.

## Migration Plan
1. Add OpenSpec change and auth SQL migration.
2. Add auth/invite persistence and cookie auth APIs.
3. Switch protected APIs and WebSocket flow to authenticated identity.
4. Add frontend auth gate and login/register screen.
5. Add invite generation script and run verification.

## Open Questions
- None. Scope and behavior were confirmed during design review.
