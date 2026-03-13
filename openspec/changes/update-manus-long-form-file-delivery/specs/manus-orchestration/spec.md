## ADDED Requirements

### Requirement: Chat runtime MUST expose basic file delivery tools by default
The system SHALL expose basic file delivery tools in the default Manus chat runtime tool catalog so long-form deliverables can be materialized as downloadable files.

#### Scenario: Prompt bundle is built without explicit file tools
- **WHEN** the chat runtime builds the default tool list for a prompt template
- **THEN** it SHALL include `file_write`, `file_read`, and `file_list`
- **AND** it SHALL preserve any explicitly configured tool entries without duplication
