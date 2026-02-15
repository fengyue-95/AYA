# Change: Add Browser-Use Right Panel With Live Feed

## Why
We need a right-side panel UI that shows the live browser-use execution process (steps + live visual feed), so users can observe the agent’s progress in real time.

## What Changes
- Add a Vue 3 + Vite + TypeScript UI panel on the right side of the app.
- Stream browser-use step events and live visual frames to the UI via WebSocket.
- Define structured JSON payloads for step events and frame updates.
- Provide a simple backend WebSocket endpoint to publish the events/frames.

## Impact
- Affected specs: `browser-use-panel` (new capability)
- Affected code: `frontend/` (new or updated), `service/`, `util/`, `test/`, `.env`, `requirements.txt`
