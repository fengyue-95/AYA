## ADDED Requirements
### Requirement: Cookie-backed authentication
The system SHALL require a valid login session before exposing authenticated chat workflows.

#### Scenario: Anonymous user opens the app
- **WHEN** `/api/auth/me` is requested without a valid auth cookie
- **THEN** the API returns `401`

#### Scenario: Successful login creates a browser session
- **WHEN** a user submits a valid mobile number and password to `/api/auth/login`
- **THEN** the API returns the authenticated user profile
- **AND** the response sets an `HttpOnly` auth cookie

### Requirement: Invite-gated registration
The system SHALL require a valid invite code to register a new account.

#### Scenario: Register with available invite code
- **GIVEN** an invite code exists with `status = 1` and `used_count < max_uses`
- **WHEN** a user submits valid registration data with that invite code
- **THEN** the system creates the user
- **AND** the system records one invite-code usage
- **AND** the system increments the invite code `used_count`

#### Scenario: Register with exhausted invite code
- **GIVEN** an invite code exists with `used_count = max_uses`
- **WHEN** a user submits registration data with that code
- **THEN** the API rejects the request with an invite-code exhaustion error

### Requirement: Frontend auth gate
The system SHALL show the login/register screen before booting the chat shell for anonymous users.

#### Scenario: Anonymous user opens the frontend
- **WHEN** the frontend bootstrap request to `/api/auth/me` returns `401`
- **THEN** the login/register screen is rendered
- **AND** the chat shell does not create or load sessions

#### Scenario: Registration returns to login
- **WHEN** registration succeeds in the frontend
- **THEN** the UI switches back to the login tab
- **AND** the UI prompts the user to log in

### Requirement: Authenticated chat ownership
The system SHALL derive user identity for session, message, chat, and Manus run APIs from the authenticated session.

#### Scenario: Authenticated user creates a session
- **WHEN** an authenticated user calls `/api/sessions`
- **THEN** the returned `user_id` matches the authenticated `users.id`

#### Scenario: Authenticated user starts a Manus run
- **WHEN** an authenticated user opens the Manus WebSocket and sends `run.start`
- **THEN** the persisted run metadata stores the authenticated `users.id`

### Requirement: Invite-code batch generation
The system SHALL provide a script that generates invite codes with a fixed usage limit.

#### Scenario: Dry-run code generation
- **WHEN** the operator runs the invite-code generator in dry-run mode
- **THEN** the script prints the generated codes and configured `max_uses`
- **AND** the script does not write to the database
