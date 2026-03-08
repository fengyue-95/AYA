# local-tools Specification (Delta)

## MODIFIED Requirements
### Requirement: Local PPTX Generation Tool
The system SHALL provide a local tool named `create_pptx` to generate editable PowerPoint files (`.pptx`) from structured slide input, including text content and optional image assets.

#### Scenario: Generate PPTX with slide images
- **GIVEN** `create_pptx` receives slide entries with valid `image_path` or `images` definitions
- **WHEN** the tool executes successfully
- **THEN** generated slides include picture shapes alongside text content

#### Scenario: Image path is invalid
- **GIVEN** `create_pptx` receives an image path that does not exist or is not a file
- **WHEN** the tool validates slide inputs
- **THEN** it returns a descriptive `error` and does not produce a broken PPTX
