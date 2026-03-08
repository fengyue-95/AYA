# local-tools Specification (Delta)

## ADDED Requirements
### Requirement: Local Image Search Tool
The system SHALL provide a local tool named `search_images` that queries image providers and returns normalized image candidates for downstream tasks.

#### Scenario: Search images from Pexels
- **GIVEN** `search_images` receives `query="autumn"` and `provider="pexels"`
- **WHEN** a valid `PEXELS_API_KEY` is present and provider API responds successfully
- **THEN** the tool returns `status="ok"` and a normalized `items` list containing image URL, author, source page, and dimensions

#### Scenario: Missing provider API key
- **GIVEN** `search_images` is called for a provider whose API key env is missing
- **WHEN** the tool validates runtime configuration
- **THEN** it returns an `error` that names the missing environment variable

### Requirement: Local Image Download Tool
The system SHALL provide a local tool named `download_image` to fetch image bytes from URL and persist files safely.

#### Scenario: Download image to session-scoped storage
- **GIVEN** tool runtime context has `session_id` and `run_id`
- **WHEN** `download_image` succeeds
- **THEN** the response contains session-scoped metadata and emits a generated-file artifact with download URL

#### Scenario: Reject non-image payload
- **GIVEN** `download_image` receives a URL that returns non-image `Content-Type`
- **WHEN** `allow_non_image` is not enabled
- **THEN** the tool returns an `error` and does not write output file
