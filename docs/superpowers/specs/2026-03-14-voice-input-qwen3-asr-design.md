# Design: Voice Input via Qwen3-ASR-Flash

## Overview
Add voice input to the chat composer. Users click to start recording and click again to stop. The audio is sent to a backend ASR proxy (Qwen3-ASR-Flash) and the recognized text is inserted into the input box (not auto-sent).

## Goals
- Provide a click-to-start / click-to-stop voice input flow.
- Insert recognized text into the existing `taskInput` field.
- Keep API credentials on the server (no client exposure).
- Surface clear errors for permission, network, or ASR failures.

## Non-Goals
- Live/streaming transcription.
- Auto-sending messages after transcription.
- Multi-language UI localization work (beyond existing Chinese UI strings).

## UX Flow and States
State machine: `idle` -> `recording` -> `transcribing` -> `idle` (or `error` -> `idle`).

Behavior:
1. Idle: button shows "Start" (or Chinese label). Click requests mic permission and starts recording.
2. Recording: button shows "Stop". Click stops recording and moves to Transcribing.
3. Transcribing: button disabled and shows "Transcribing...". When done, text is inserted into input.
4. Error: show error toast/message, return to Idle.

Insertion rules:
- If `taskInput` is empty: set to transcript text.
- If `taskInput` has content: append a newline, then transcript.
- Keep focus in the input field after insertion.

Both composer variants (hero and compact) share the same recording state to prevent double recording.

## Frontend Design
### Components
- Add a voice button to both `input-voice` regions in `App.template.html`.
- Use a single shared controller in `App.logic.ts`.

### State
- `voiceState: 'idle' | 'recording' | 'transcribing'`
- `voiceError: string`
- `mediaRecorder: MediaRecorder | null`
- `recordedChunks: BlobPart[]`

### Recording
- Prefer `audio/webm;codecs=opus` if supported; fallback to browser default.
- On start: request mic permission, create `MediaRecorder`, collect chunks on `dataavailable`.
- On stop: create `Blob`, call `transcribeAudio(blob)`.

### Transcription
- `transcribeAudio(blob)` posts `multipart/form-data` to `/api/asr`.
- On success: insert transcript into `taskInput` with the rules above.
- On failure: set `voiceError`, show UI feedback, return to idle.

### Error Handling
- Permission denied: show "Microphone permission denied" (or Chinese equivalent) and return idle.
- Unsupported browser: show "Recording not supported".
- Network/ASR error: show "Transcription failed" with retry option (manual retry by user).

## Backend Design
### Endpoint
`POST /api/asr`

Request:
- `multipart/form-data`
- `file` (required): audio blob
- `format` (optional): file extension or mime hint (e.g., `webm`)
- `lang` (optional): default `zh`

Response:
```json
{ "text": "<recognized text>" }
```

Errors:
- `400` missing/invalid audio
- `502` upstream ASR failure
- `500` internal error

### Implementation
- Create `api/asr.py` with FastAPI router.
- Validate file size and mime type (allow `audio/webm`, `audio/ogg`, `audio/wav`, `audio/mpeg`).
- Forward audio to Qwen3-ASR-Flash with server-side API key.
- If upstream rejects format, map to `400` with a clear message.

Configuration:
- `QWEN_ASR_API_KEY` (required)
- `QWEN_ASR_BASE_URL` (optional; default to official endpoint)
- Optional limits: `ASR_MAX_BYTES` (e.g., 10 MB) and `ASR_TIMEOUT_SECONDS`.

## Security and Privacy
- API key stored server-side only.
- Input size limits to prevent abuse.
- Minimal logging of audio (no persistent storage).

## Testing
- Frontend: unit tests for state transitions and insertion behavior.
- Backend: unit tests for validation and error mapping; integration test with mocked ASR client.

## Open Questions
- Confirm supported audio formats for Qwen3-ASR-Flash; adjust `MediaRecorder` output or add server conversion if needed.

## Rollout
- Behind a feature flag if desired; otherwise enabled by default.

