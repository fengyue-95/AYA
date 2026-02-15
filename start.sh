#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Load .env if present (safely parse KEY=VALUE lines only)
if [[ -f "$ROOT_DIR/.env" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    # Skip empty lines and comments
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    # Only accept KEY=VALUE lines
    if [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; then
      key="${line%%=*}"
      val="${line#*=}"
      export "${key}=${val}"
    fi
  done < "$ROOT_DIR/.env"
fi

WS_HOST="${BROWSER_USE_WS_HOST:-0.0.0.0}"
WS_PORT="${BROWSER_USE_WS_PORT:-8000}"
VITE_PORT="${VITE_PORT:-5173}"
VITE_WS_URL="${VITE_BROWSER_USE_WS_URL:-ws://localhost:${WS_PORT}/ws/browser-use}"

kill_port() {
  local port="$1"
  local pids
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$pids" ]]; then
    echo "[start] Port $port in use, stopping: $pids"
    kill $pids || true
    sleep 1
    pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "$pids" ]]; then
      echo "[start] Forcing stop on port $port: $pids"
      kill -9 $pids || true
    fi
  fi
}

cleanup() {
  echo "[start] Shutting down..."
  if [[ -n "${BACK_PID:-}" ]]; then
    kill "$BACK_PID" 2>/dev/null || true
  fi
  if [[ -n "${FRONT_PID:-}" ]]; then
    kill "$FRONT_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

kill_port "$WS_PORT"
kill_port "$VITE_PORT"

mkdir -p "$ROOT_DIR/output"

echo "[start] Starting backend WebSocket server on ${WS_HOST}:${WS_PORT}"
(
  cd "$ROOT_DIR"
  python -m uvicorn service.browser_use_ws:app --host "$WS_HOST" --port "$WS_PORT"
) >"$ROOT_DIR/output/browser_use_ws.log" 2>&1 &
BACK_PID=$!

echo "[start] Starting frontend on :${VITE_PORT} (WS: ${VITE_WS_URL})"
(
  cd "$ROOT_DIR/frontend"
  export VITE_BROWSER_USE_WS_URL="$VITE_WS_URL"
  npm run dev -- --host 0.0.0.0 --port "$VITE_PORT"
) >"$ROOT_DIR/output/browser_use_frontend.log" 2>&1 &
FRONT_PID=$!

echo "[start] Backend PID: $BACK_PID"
echo "[start] Frontend PID: $FRONT_PID"
echo "[start] Logs: output/browser_use_ws.log, output/browser_use_frontend.log"
echo "[start] Press Ctrl+C to stop."

wait
