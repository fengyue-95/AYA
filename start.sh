#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

# Load .env if present (safely parse KEY=VALUE lines only)
if [[ -f "$ROOT_DIR/.env" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    if [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; then
      key="${line%%=*}"
      val="${line#*=}"
      export "${key}=${val}"
    fi
  done < "$ROOT_DIR/.env"
fi

APP_HOST="${AYA_APP_HOST:-0.0.0.0}"
APP_PORT="${AYA_APP_PORT:-8000}"
VITE_PORT="${VITE_PORT:-5174}"
BACKEND_BASE_URL="${VITE_BACKEND_BASE_URL:-http://localhost:${APP_PORT}}"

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

kill_port "$APP_PORT"
kill_port "$VITE_PORT"

mkdir -p "$ROOT_DIR/output"

echo "[start] Starting API server on ${APP_HOST}:${APP_PORT}"
(
  cd "$BACKEND_DIR"
  python -m uvicorn service.app:app --host "$APP_HOST" --port "$APP_PORT"
) >"$ROOT_DIR/output/aya_api.log" 2>&1 &
BACK_PID=$!

echo "[start] Starting frontend on :${VITE_PORT} (backend: ${BACKEND_BASE_URL})"
(
  cd "$FRONTEND_DIR"
  export VITE_BACKEND_BASE_URL="$BACKEND_BASE_URL"
  npm run dev -- --host 0.0.0.0 --port "$VITE_PORT"
) >"$ROOT_DIR/output/aya_frontend.log" 2>&1 &
FRONT_PID=$!

echo "[start] Backend PID: $BACK_PID"
echo "[start] Frontend PID: $FRONT_PID"
echo "[start] Logs: output/aya_api.log, output/aya_frontend.log"
echo "[start] Press Ctrl+C to stop."

wait
