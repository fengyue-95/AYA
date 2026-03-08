# local-tools Specification (Delta)

## ADDED Requirements
### Requirement: Local PPTX Generation Tool
The system SHALL provide a local tool named `create_pptx` to generate editable PowerPoint files (`.pptx`) from structured slide input.

#### Scenario: Generate PPTX from structured slides
- **GIVEN** `create_pptx` receives `output_path` and a non-empty `slides` array
- **WHEN** the tool executes with valid inputs
- **THEN** it writes a `.pptx` file to the resolved path and returns `status="ok"` with file metadata

#### Scenario: Normalize output extension
- **GIVEN** `output_path` is provided without `.pptx` suffix
- **WHEN** the tool resolves output path
- **THEN** it appends `.pptx` automatically before writing

#### Scenario: Dependency missing
- **GIVEN** runtime environment does not have `python-pptx` installed
- **WHEN** `create_pptx` is invoked
- **THEN** the tool returns an `error` describing the missing dependency without crashing tool discovery

### Requirement: Session-Scoped PPT Artifacts
The system SHALL route generated PPT files through session-scoped storage when runtime session context exists.

#### Scenario: Emit generated file metadata for session output
- **GIVEN** a bound tool runtime context with `session_id` and `run_id`
- **WHEN** `create_pptx` successfully generates a file
- **THEN** the response includes session-scoped metadata and emits a generated file artifact including download URL
