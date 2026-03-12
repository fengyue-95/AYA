## ADDED Requirements

### Requirement: Session-scoped chat attachment upload
The system SHALL accept image and document attachments uploaded for a chat session and store them in session-scoped storage before the message is sent.

#### Scenario: Upload an image attachment
- **GIVEN** a valid `session_id`
- **WHEN** the client uploads a PNG or JPEG attachment for chat input
- **THEN** the server stores the file under that session's attachment scope
- **AND** returns attachment metadata including `attachment_id`, `name`, `mime_type`, `size`, `kind`, and `download_url`

#### Scenario: Reject an invalid attachment
- **WHEN** the client uploads a file that exceeds the configured limits or is not an allowed image/document type
- **THEN** the server rejects the upload with a validation error

#### Scenario: Paste an image into the composer
- **GIVEN** the user focuses the chat composer
- **WHEN** the user pastes an image from the clipboard
- **THEN** the client converts the pasted image into an uploadable attachment
- **AND** uploads it through the same session-scoped attachment API
- **AND** shows it in the pending attachment list before send

### Requirement: Structured chat message parts
The system SHALL accept structured user message parts for chat input while remaining backward compatible with legacy plain-text messages.

#### Scenario: Send a mixed text-and-attachment message
- **WHEN** the client sends a user message with text plus image and document attachment references
- **THEN** the chat API accepts the message without requiring the attachments to be inlined into `content`

#### Scenario: Preserve legacy plain-text behavior
- **WHEN** the client sends a user message containing only `content`
- **THEN** the system treats it as a valid text-only message
- **AND** the generated response behavior remains unchanged

### Requirement: Attachment-aware chat routing
The system SHALL route chat requests according to the attachment types referenced by the latest user message.

#### Scenario: Image attachment uses multimodal generation
- **GIVEN** the latest user message references at least one valid image attachment
- **WHEN** the chat request is processed
- **THEN** the system routes generation through a multimodal-capable model path

#### Scenario: Document attachment uses extracted text context
- **GIVEN** the latest user message references a supported document attachment
- **WHEN** the chat request is processed
- **THEN** the system extracts bounded text from the document
- **AND** injects that extracted text into the model context

#### Scenario: Mixed image and document attachments
- **GIVEN** the latest user message references both image and document attachments
- **WHEN** the chat request is processed
- **THEN** the system includes images in the multimodal request
- **AND** includes extracted document text in the same turn's context

### Requirement: Graceful handling for unsupported document types
The system SHALL preserve uploaded document metadata even when the file type is not supported for model-side parsing.

#### Scenario: Unsupported document type is uploaded
- **GIVEN** the user uploads a document type that is allowed to store but not supported for text extraction
- **WHEN** the document is referenced in a chat message
- **THEN** the message is accepted and persisted
- **AND** the assistant response indicates that the file was uploaded but is not yet supported for content parsing

### Requirement: Attachment persistence in chat history
The system SHALL persist chat attachment metadata so that sent attachments can be replayed in session history.

#### Scenario: Reload session with attachment messages
- **GIVEN** a session contains user messages with uploaded attachments
- **WHEN** the client loads message history for that session
- **THEN** each affected message includes its attachment metadata for rendering and replay
