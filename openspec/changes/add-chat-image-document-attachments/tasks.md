## 1. Backend API and Storage
- [x] 1.1 Add a chat attachment upload API with session-scoped storage, validation, and standardized attachment metadata.
- [x] 1.2 Extend HTTP `/api/chat` and WebSocket `run.start` message schemas to accept structured `parts` / `attachments` while preserving legacy `content`.
- [x] 1.3 Persist attachment metadata and structured message parts into `chat_messages.extra_info`, and expose attachment data in session history APIs.

## 2. Attachment Processing and Routing
- [x] 2.1 Add attachment normalization and server-side validation helpers for image and document inputs.
- [x] 2.2 Add document text extraction for supported file types and bounded context assembly for prompt injection.
- [x] 2.3 Add an attachment-aware chat generation path that routes image turns to a multimodal model and document turns to extraction-augmented text generation.
- [x] 2.4 Return clear user-facing errors for unsupported or failed attachment parsing cases.

## 3. Frontend Composer and History
- [x] 3.1 Add image/document pickers, pasted-image capture, pending attachment chips, upload lifecycle, and removal actions in the chat composer.
- [x] 3.2 Send structured message payloads over HTTP and WebSocket, including uploaded attachment references.
- [x] 3.3 Render sent attachment cards in chat history and restored sessions.

## 4. Verification
- [x] 4.1 Add backend tests for upload validation, message schema compatibility, attachment persistence, and routing decisions.
- [x] 4.2 Add tests or documented manual verification steps for frontend attachment send/replay flows.
