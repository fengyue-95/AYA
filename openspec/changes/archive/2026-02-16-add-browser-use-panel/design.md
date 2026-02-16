## Context
We are adding a right-side panel UI that shows browser-use execution in real time, including step logs and a live visual feed of the browser.

## Goals / Non-Goals
- Goals:
  - Stream real-time execution events and frames to the UI.
  - Render a live panel with timeline and current page view.
  - Keep the integration simple and low-latency.
- Non-Goals:
  - Full WebRTC streaming or remote control.
  - Persisting entire session videos.

## Decisions
- Use WebSocket for push updates (steps + frame data).
- Use Vue 3 + Vite + TypeScript for the UI panel.
- Send image frames as base64-encoded JPEG/PNG for simplicity.

## Risks / Trade-offs
- Base64 frames increase bandwidth compared to video streaming.
- Need to tune FPS / compression to balance load and responsiveness.

## Migration Plan
- Add env configuration for WebSocket endpoint.
- Implement backend event publishing and UI consumption.

## Open Questions
- None.
