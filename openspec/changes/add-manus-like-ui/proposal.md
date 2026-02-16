# Change: Add Manus-like UI Layout

## Why
We need a UI that visually matches the provided Manus screenshots to prototype the product experience.

## What Changes
- Add a new Manus-like layout and styling in the existing Vue frontend.
- Provide two UI states: landing (empty) and active task (conversation + progress).
- Keep current browser-use panel integration aligned with the new layout.

## Impact
- Affected code: `frontend/src/App.vue`, `frontend/src/style.css`, optional assets.
- New spec: `frontend-ui` capability.
