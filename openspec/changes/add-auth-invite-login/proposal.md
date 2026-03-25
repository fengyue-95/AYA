# Change: Add auth invite login

## Why
AYA currently uses a hard-coded user id and has no real login boundary.

## What Changes
- Add cookie-backed auth APIs for register, login, logout, and current-user lookup.
- Add `users`, `invite_codes`, and `invite_code_usages` persistence for invite-gated signup.
- Guard the frontend app bootstrap so anonymous users see a login/register screen before chat loads.
- Replace hard-coded user identity in session/chat/manus entrypoints with the authenticated user.
- Add a batch invite-code generation script that can insert codes with a fixed usage limit.

## Impact
- Affected specs: `auth-session`
- Affected code:
  - `api/session.py`
  - `api/message.py`
  - `api/chat.py`
  - `api/manus_ws.py`
  - `service/app.py`
  - `frontend/src/App.logic.ts`
  - `frontend/src/App.template.html`
  - `frontend/src/App.css`
  - new auth helpers under `api/`, `service/auth/`, and `service/storage/mysql_*`
- Affected data:
  - add auth and invite SQL migration
  - keep using existing `chat_sessions.user_id` and `chat_run_tasks.user_id`, but store real `users.id`
