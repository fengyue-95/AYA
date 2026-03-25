# Auth Invite Login Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build cookie-based authentication, invite-code-gated registration, and a guarded login shell so AYA no longer depends on the hard-coded `19950617` user.

**Architecture:** Add a small auth stack on the FastAPI side (`api` dependency helpers, auth service, MySQL auth DAO, signed cookie helpers) and keep the existing chat stack intact by injecting the authenticated user at the API boundary. On the frontend, keep the current single-page shell, but add a top-level auth gate and an isolated auth screen component so the existing chat UI only boots after `/api/auth/me` succeeds.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy 2, PyMySQL/MySQL, Vue 3, TypeScript, Vite, pytest, Vitest

---

## File Map

**OpenSpec**
- Create: `openspec/changes/add-auth-invite-login/proposal.md`
- Create: `openspec/changes/add-auth-invite-login/tasks.md`
- Create: `openspec/changes/add-auth-invite-login/design.md`
- Create: `openspec/changes/add-auth-invite-login/specs/auth-session/spec.md`

**Backend**
- Create: `api/auth.py`
- Create: `api/auth_deps.py`
- Create: `service/auth/passwords.py`
- Create: `service/auth/session_cookie.py`
- Create: `service/auth/service.py`
- Create: `service/storage/mysql_dao/auth_dao.py`
- Create: `service/storage/mysql_auth_service.py`
- Create: `sql/005_create_auth_invite_tables.sql`
- Create: `scripts/generate_invite_codes.py`
- Modify: `service/app.py`
- Modify: `service/storage/mysql_dao/db.py`
- Modify: `test/mysql/mysql_test_base.py`
- Modify: `api/session.py`
- Modify: `api/message.py`
- Modify: `api/chat.py`
- Modify: `api/manus_ws.py`

**Backend Tests**
- Create: `test/api/auth_api_test.py`
- Create: `test/service/auth_service_test.py`
- Create: `test/mysql/test_auth_dao.py`
- Modify: `test/api/session_api_test.py`
- Modify: `test/api/message_api_test.py`
- Modify: `test/api/chat_api_test.py`
- Modify: `test/api/manus_ws_test.py`

**Frontend**
- Create: `frontend/src/components/AuthScreen.vue`
- Create: `frontend/src/auth/client.ts`
- Create: `frontend/src/auth/session.ts`
- Create: `frontend/src/auth/session.test.ts`
- Create: `frontend/vitest.config.ts`
- Modify: `frontend/package.json`
- Modify: `frontend/package-lock.json`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.logic.ts`
- Modify: `frontend/src/App.template.html`
- Modify: `frontend/src/App.css`

## Chunk 1: Spec Gate and Persistence Backbone

### Task 1: Scaffold the OpenSpec change and gate implementation on approval

**Files:**
- Create: `openspec/changes/add-auth-invite-login/proposal.md`
- Create: `openspec/changes/add-auth-invite-login/tasks.md`
- Create: `openspec/changes/add-auth-invite-login/design.md`
- Create: `openspec/changes/add-auth-invite-login/specs/auth-session/spec.md`
- Reference: `docs/superpowers/specs/2026-03-25-auth-invite-login-design.md`

- [ ] **Step 1: Write the failing OpenSpec delta files**

```md
## ADDED Requirements
### Requirement: Cookie-backed authentication
The system SHALL require a valid login session before exposing authenticated chat workflows.

#### Scenario: Anonymous user opens the app
- **WHEN** `/api/auth/me` is requested without a valid auth cookie
- **THEN** the API returns `401`
```

- [ ] **Step 2: Validate the change and confirm any missing sections**

Run: `openspec validate add-auth-invite-login --strict --no-interactive`
Expected: FAIL until `proposal.md`, `tasks.md`, and the delta spec all satisfy OpenSpec formatting rules.

- [ ] **Step 3: Fill in proposal, tasks, and design from the approved spec**

```md
# Change: Add auth invite login

## Why
AYA currently uses a hard-coded user id and has no real login boundary.

## What Changes
- Add cookie-backed auth APIs
- Add users, invite codes, and invite code usages persistence
- Guard the frontend entrypoint and chat/session APIs
```

- [ ] **Step 4: Re-run validation until the OpenSpec change is clean**

Run: `openspec validate add-auth-invite-login --strict --no-interactive`
Expected: PASS

- [ ] **Step 5: Commit the spec scaffold**

```bash
git add openspec/changes/add-auth-invite-login
git commit -m "spec: scaffold auth invite login change"
```

### Task 2: Add MySQL auth models and registration transaction helpers

**Files:**
- Create: `service/storage/mysql_dao/auth_dao.py`
- Create: `service/storage/mysql_auth_service.py`
- Create: `service/auth/passwords.py`
- Create: `service/auth/service.py`
- Create: `sql/005_create_auth_invite_tables.sql`
- Modify: `service/storage/mysql_dao/db.py`
- Modify: `test/mysql/mysql_test_base.py`
- Test: `test/service/auth_service_test.py`
- Test: `test/mysql/test_auth_dao.py`

- [ ] **Step 1: Write failing unit tests for uniqueness, invite usage, and password hashing**

```python
def test_register_user_consumes_one_invite_use(monkeypatch) -> None:
    invite = SimpleNamespace(id=1, code="AYA-001", max_uses=3, used_count=1, status=1)
    monkeypatch.setattr(auth_service, "get_invite_code_for_update", lambda *_args, **_kwargs: invite)
    user = auth_service.register_user(
        mobile="13800138000",
        email="alice@example.com",
        username="alice",
        password="Secret123!",
        invite_code="AYA-001",
    )
    assert user.username == "alice"
```

- [ ] **Step 2: Run the targeted tests and confirm they fail for the expected missing auth primitives**

Run: `uv run pytest test/service/auth_service_test.py test/mysql/test_auth_dao.py -q`
Expected: FAIL with missing imports/functions such as `register_user`, `UserDAO`, or `InviteCodesDAO`.

- [ ] **Step 3: Implement the minimal persistence layer**

```python
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mobile: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
```

- [ ] **Step 4: Implement the registration transaction and stdlib password hashing**

```python
def hash_password(password: str, *, iterations: int = 200_000) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${base64.b64encode(digest).decode('ascii')}"
```

- [ ] **Step 5: Re-run the auth persistence tests until they pass**

Run: `uv run pytest test/service/auth_service_test.py test/mysql/test_auth_dao.py -q`
Expected: PASS

- [ ] **Step 6: Commit the persistence slice**

```bash
git add service/storage/mysql_dao/auth_dao.py service/storage/mysql_auth_service.py service/auth/passwords.py service/auth/service.py service/storage/mysql_dao/db.py test/mysql/mysql_test_base.py test/service/auth_service_test.py test/mysql/test_auth_dao.py sql/005_create_auth_invite_tables.sql
git commit -m "feat(auth): add auth persistence and invite transactions"
```

## Chunk 2: Cookie Auth APIs and Protected Backend Boundaries

### Task 3: Add auth cookie helpers and HTTP auth endpoints

**Files:**
- Create: `api/auth.py`
- Create: `api/auth_deps.py`
- Create: `service/auth/session_cookie.py`
- Modify: `service/app.py`
- Test: `test/api/auth_api_test.py`

- [ ] **Step 1: Write failing API tests for register, login, logout, and me**

```python
def test_login_sets_http_only_cookie(monkeypatch) -> None:
    monkeypatch.setattr(auth_api, "authenticate_user", lambda **_kwargs: SimpleNamespace(id=7, mobile="13800138000", email="a@b.com", username="alice"))
    client = _build_client()
    resp = client.post("/api/auth/login", json={"mobile": "13800138000", "password": "Secret123!"})
    assert resp.status_code == 200
    assert "HttpOnly" in resp.headers["set-cookie"]
```

- [ ] **Step 2: Run the auth API tests and confirm they fail because the router and cookie helpers do not exist yet**

Run: `uv run pytest test/api/auth_api_test.py -q`
Expected: FAIL with missing `api.auth`, missing router registration, or missing cookie helpers.

- [ ] **Step 3: Implement the minimal signed-cookie helper and shared current-user dependency**

```python
def sign_auth_cookie(payload: dict[str, Any], secret: str) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"
```

- [ ] **Step 4: Implement `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, and `GET /api/auth/me`**

```python
@router.post("/auth/login", response_model=AuthUserResponse)
def login(payload: LoginRequest, response: Response) -> AuthUserResponse:
    user = authenticate_user(mobile=payload.mobile, password=payload.password)
    token = build_auth_cookie_value(user_id=user.id)
    response.set_cookie("aya_auth", token, httponly=True, samesite="lax")
    return AuthUserResponse.model_validate(user)
```

- [ ] **Step 5: Re-run the auth API tests until they pass**

Run: `uv run pytest test/api/auth_api_test.py -q`
Expected: PASS

- [ ] **Step 6: Commit the auth API slice**

```bash
git add api/auth.py api/auth_deps.py service/auth/session_cookie.py service/app.py test/api/auth_api_test.py
git commit -m "feat(auth): add cookie auth endpoints"
```

### Task 4: Inject the authenticated user into existing session/chat/manus entrypoints

**Files:**
- Modify: `api/session.py`
- Modify: `api/message.py`
- Modify: `api/chat.py`
- Modify: `api/manus_ws.py`
- Modify: `test/api/session_api_test.py`
- Modify: `test/api/message_api_test.py`
- Modify: `test/api/chat_api_test.py`
- Modify: `test/api/manus_ws_test.py`

- [ ] **Step 1: Write failing tests that prove existing APIs ignore anonymous users and prefer the cookie user over request payloads**

```python
def test_create_session_uses_authenticated_user(monkeypatch) -> None:
    monkeypatch.setattr(session_api, "require_current_user", lambda *_args, **_kwargs: SimpleNamespace(id=7))
    result = session_api.create_session(payload=session_api.CreateSessionRequest(), current_user=SimpleNamespace(id=7))
    assert result.user_id == 7
```

- [ ] **Step 2: Run the protected API tests and confirm they fail because the routes still trust `user_id` from the request**

Run: `uv run pytest test/api/session_api_test.py test/api/message_api_test.py test/api/chat_api_test.py test/api/manus_ws_test.py -q`
Expected: FAIL with assertions still returning `19950617` or accepting anonymous access.

- [ ] **Step 3: Add auth dependencies to the HTTP routes and WebSocket handshake**

```python
@router.post("/sessions", response_model=CreateSessionResponse)
def create_session(
    payload: CreateSessionRequest,
    current_user: AuthenticatedUser = Depends(require_current_user),
) -> CreateSessionResponse:
    session_id = str(uuid.uuid4())
    return CreateSessionResponse(session_id=session_id, user_id=current_user.id)
```

- [ ] **Step 4: Update the WebSocket `run.start` flow to derive `user_id` from `websocket.cookies`**

```python
current_user = require_current_user_from_websocket(websocket)
req = RunStartRequest.model_validate(payload)
req_user_id = current_user.id
await asyncio.to_thread(persist_run_init, run_id, req.session_id, req_user_id)
```

- [ ] **Step 5: Re-run the protected API tests until they pass**

Run: `uv run pytest test/api/session_api_test.py test/api/message_api_test.py test/api/chat_api_test.py test/api/manus_ws_test.py -q`
Expected: PASS

- [ ] **Step 6: Commit the protected-boundary changes**

```bash
git add api/session.py api/message.py api/chat.py api/manus_ws.py test/api/session_api_test.py test/api/message_api_test.py test/api/chat_api_test.py test/api/manus_ws_test.py
git commit -m "feat(auth): guard session and chat entrypoints"
```

## Chunk 3: Frontend Auth Shell, Invite Script, and Verification

### Task 5: Add frontend auth client, guarded bootstrap flow, and login/register screen

**Files:**
- Create: `frontend/src/components/AuthScreen.vue`
- Create: `frontend/src/auth/client.ts`
- Create: `frontend/src/auth/session.ts`
- Create: `frontend/src/auth/session.test.ts`
- Create: `frontend/vitest.config.ts`
- Modify: `frontend/package.json`
- Modify: `frontend/package-lock.json`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.logic.ts`
- Modify: `frontend/src/App.template.html`
- Modify: `frontend/src/App.css`

- [ ] **Step 1: Add a failing frontend test for auth bootstrap and logout state resets**

```ts
import { describe, expect, it } from "vitest";
import { bootstrapAuthState } from "./session";

it("returns anonymous when /api/auth/me rejects", async () => {
  const state = await bootstrapAuthState(async () => {
    throw new Error("401");
  });
  expect(state.status).toBe("anonymous");
});
```

- [ ] **Step 2: Install the minimal test harness and verify the new auth test fails**

Run: `cd frontend && npm install -D vitest jsdom @vue/test-utils`
Run: `cd frontend && npm exec vitest run src/auth/session.test.ts`
Expected: FAIL because `bootstrapAuthState` and the auth modules do not exist yet.

- [ ] **Step 3: Implement the auth client and state helpers**

```ts
export async function fetchCurrentUser(): Promise<AuthUser> {
  const resp = await fetch("/api/auth/me", { credentials: "include" });
  if (!resp.ok) throw new Error(String(resp.status));
  return (await resp.json()) as AuthUser;
}
```

- [ ] **Step 4: Add the `AuthScreen` component and branch the app shell on auth state**

```ts
const authStatus = ref<"checking" | "anonymous" | "authenticated">("checking");

onMounted(async () => {
  const result = await bootstrapAuthState(fetchCurrentUser);
  authStatus.value = result.status;
  currentUser.value = result.user ?? null;
  if (result.status === "authenticated") {
    await fetchBrowserHitlConfig();
    await fetchMcpServers();
    await createSession();
  }
});
```

- [ ] **Step 5: Re-run the frontend auth test and a production build**

Run: `cd frontend && npm exec vitest run src/auth/session.test.ts`
Expected: PASS

Run: `cd frontend && npm run build`
Expected: PASS

- [ ] **Step 6: Commit the frontend auth shell**

```bash
git add frontend/package.json frontend/package-lock.json frontend/vitest.config.ts frontend/src/components/AuthScreen.vue frontend/src/auth/client.ts frontend/src/auth/session.ts frontend/src/auth/session.test.ts frontend/src/App.vue frontend/src/App.logic.ts frontend/src/App.template.html frontend/src/App.css
git commit -m "feat(frontend): add auth gate and login screen"
```

### Task 6: Add the invite code generation script and finish end-to-end verification

**Files:**
- Create: `scripts/generate_invite_codes.py`
- Modify: `test/service/auth_service_test.py`
- Reference: `sql/005_create_auth_invite_tables.sql`

- [ ] **Step 1: Add a failing test for deterministic code generation and max-use insertion payloads**

```python
def test_build_invite_rows_respects_prefix_and_max_uses() -> None:
    rows = build_invite_rows(count=2, prefix="AYA", length=8, max_uses=5)
    assert len(rows) == 2
    assert all(item["code"].startswith("AYA-") for item in rows)
    assert all(item["max_uses"] == 5 for item in rows)
```

- [ ] **Step 2: Run the service test and confirm it fails because the helper/script is missing**

Run: `uv run pytest test/service/auth_service_test.py -q`
Expected: FAIL on missing `build_invite_rows` or similar helper.

- [ ] **Step 3: Implement the generator helper and CLI wrapper**

```python
def build_invite_rows(*, count: int, prefix: str, length: int, max_uses: int) -> list[dict[str, Any]]:
    alphabet = string.ascii_uppercase + string.digits
    rows: list[dict[str, Any]] = []
    while len(rows) < count:
        raw = "".join(secrets.choice(alphabet) for _ in range(length))
        code = f"{prefix}-{raw}" if prefix else raw
        rows.append({"code": code, "max_uses": max_uses, "used_count": 0, "status": 1})
    return rows
```

- [ ] **Step 4: Re-run backend tests plus script verification and confirm all pass**

Run: `uv run pytest test/api/auth_api_test.py test/service/auth_service_test.py test/api/session_api_test.py test/api/message_api_test.py test/api/chat_api_test.py test/api/manus_ws_test.py -q`
Expected: PASS

Run: `uv run python scripts/generate_invite_codes.py --count 3 --max-uses 5 --prefix AYA --length 8 --dry-run`
Expected: print 3 invite rows with `max_uses=5` and no DB writes.

- [ ] **Step 5: Do the manual browser smoke test and commit**

Run: `cd frontend && npm run dev -- --host 0.0.0.0 --port 5174`
Expected:
- Anonymous open shows the new auth screen, not the chat shell
- Registration with a valid invite returns to the login tab with a success message
- Login succeeds with mobile + password and boots the chat shell
- Logout returns to the auth screen and clears session-specific UI state

```bash
git add scripts/generate_invite_codes.py test/service/auth_service_test.py
git commit -m "feat(auth): add invite code generation script"
```
