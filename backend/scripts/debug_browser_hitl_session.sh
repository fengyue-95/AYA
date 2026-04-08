#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || "${1:-}" == "" ]]; then
  cat <<'USAGE'
Usage:
  scripts/debug_browser_hitl_session.sh <session_id>

Optional env vars:
  SERVICE=app                          # docker compose service name
  AYA_API_HOST_PORT=18000              # api host port
  BROWSER_HITL_DEBUG_API_BASE=http://127.0.0.1:18000
  INTERVAL=1                           # poll interval seconds
  LOG_TAIL=400                         # docker compose logs --tail

Example:
  scripts/debug_browser_hitl_session.sh 9d50567b-9990-47cc-bcc2-bab2782198ae
USAGE
  exit 1
fi

SESSION_ID="$1"
SERVICE="${SERVICE:-app}"
API_PORT="${AYA_API_HOST_PORT:-18000}"
API_BASE="${BROWSER_HITL_DEBUG_API_BASE:-http://127.0.0.1:${API_PORT}}"
INTERVAL="${INTERVAL:-1}"
LOG_TAIL="${LOG_TAIL:-400}"

set +e
services_output="$(docker compose ps --status running --services 2>&1)"
ps_rc=$?
set -e
if [[ $ps_rc -ne 0 ]]; then
  echo "[error] docker compose ps failed:"
  echo "$services_output"
  exit 3
fi
if ! printf '%s\n' "$services_output" | rg -xq "$SERVICE"; then
  echo "[error] service '$SERVICE' is not running."
  echo "Run: docker compose up -d $SERVICE"
  exit 2
fi

LOG_FILE="$(mktemp -t browser_hitl_debug.XXXXXX.log)"
cleanup() {
  if [[ -n "${LOG_PID:-}" ]]; then
    kill "$LOG_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$LOG_FILE"
}
trap cleanup EXIT INT TERM

# Follow app logs and keep only session-relevant lines + common failure markers.
docker compose logs -f --tail "$LOG_TAIL" "$SERVICE" 2>&1 \
  | rg --line-buffered -i "${SESSION_ID}|/api/browser-hitl/sessions/.*/stop|BrowserSessionTimeout|BrowserSessionStopped|browser session is not completed yet|run.error|run.completed" \
  > "$LOG_FILE" &
LOG_PID=$!

echo "[info] tracking session=$SESSION_ID service=$SERVICE api=$API_BASE interval=${INTERVAL}s"
echo "[info] press Ctrl+C to stop"

while true; do
  ts="$(date '+%Y-%m-%d %H:%M:%S')"
  snapshot="$(curl -fsS --max-time 5 "$API_BASE/api/browser-hitl/sessions/$SESSION_ID" || true)"

  if [[ -z "$snapshot" ]]; then
    echo "[$ts] snapshot: request failed (empty response)."
  else
    parsed="$(python3 - "$snapshot" <<'PY'
import json
import sys

raw = sys.argv[1]
try:
    data = json.loads(raw)
except Exception as exc:
    print("unknown")
    print(f"snapshot parse error: {exc}")
    sys.exit(0)

status = str(data.get("status") or "").strip().lower() or "unknown"
result = data.get("result")
error = str(data.get("error") or "").strip()
logs = data.get("logs") or []
last_log = str(logs[-1]) if isinstance(logs, list) and logs else ""

if isinstance(result, str):
    result_len = len(result)
    result_preview = result.replace("\n", " ")[:100]
else:
    result_len = 0 if result is None else len(str(result))
    result_preview = "" if result is None else str(result).replace("\n", " ")[:100]

print(status)
print(
    f"status={status} result_len={result_len} error={error or '-'} "
    f"result_preview={result_preview or '-'} last_log={last_log or '-'}"
)
PY
)"
    status="$(printf '%s\n' "$parsed" | sed -n '1p')"
    detail="$(printf '%s\n' "$parsed" | sed -n '2p')"
    echo "[$ts] $detail"

    if [[ "$status" == "done" || "$status" == "failed" || "$status" == "stopped" ]]; then
      echo "[$ts] terminal status reached: $status"
      echo "[info] recent matched logs:"
      tail -n 30 "$LOG_FILE" || true
      exit 0
    fi
  fi

  echo "[$ts] recent matched logs (tail 6):"
  tail -n 6 "$LOG_FILE" || true
  sleep "$INTERVAL"
done
