#!/usr/bin/env bash
set -euo pipefail

DISPLAY_VALUE="${DISPLAY:-:99}"
export DISPLAY="${DISPLAY_VALUE}"

if ! pgrep -f "Xvfb ${DISPLAY_VALUE}" >/dev/null 2>&1; then
  Xvfb "${DISPLAY_VALUE}" -screen 0 1920x1080x24 -ac +extension GLX +render -noreset &
fi

if ! pgrep -f "x11vnc .*${DISPLAY_VALUE}" >/dev/null 2>&1; then
  x11vnc -display "${DISPLAY_VALUE}" -forever -shared -nopw -rfbport 5900 -listen 0.0.0.0 &
fi

if ! pgrep -f "websockify .*6080" >/dev/null 2>&1; then
  websockify --web=/usr/share/novnc 0.0.0.0:6080 localhost:5900 &
fi

exec python -m uvicorn service.app:app --host "${AYA_APP_HOST:-0.0.0.0}" --port "${AYA_APP_PORT:-8000}"
