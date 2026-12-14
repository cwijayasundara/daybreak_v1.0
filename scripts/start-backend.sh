#!/usr/bin/env bash
# Start the backend: the API, the Lanterns (persistent agents: their scheduler, triggers, data watches and
# email/Slack delivery all run inside this process), and the built UI from web/dist.
#
#   scripts/start-backend.sh                http://127.0.0.1:8010  (DAYBREAK_PORT to change)
#   scripts/start-backend.sh --reload       restart automatically on Python code changes
#   scripts/start-backend.sh --no-lanterns  API only: this server does not run Lanterns (another one does)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${DAYBREAK_PORT:-8010}"
for arg in "$@"; do
  case "$arg" in
    --reload) export DAYBREAK_RELOAD=1 ;;
    --no-lanterns) export DAYBREAK_LANTERNS=off ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

fail() { echo "$*" >&2; exit 1; }
port_open() { nc -z 127.0.0.1 "$1" >/dev/null 2>&1; }

[ -d "$ROOT/backend/.venv" ] || fail "Backend not set up. Run scripts/setup.sh first."
if grep -qE '^DAYBREAK_DATABASE_URL=.+5433' "$ROOT/backend/.env" 2>/dev/null; then
  port_open 5433 || fail "Postgres is not running on :5433. Run scripts/setup.sh (or: docker compose start)."
fi
if grep -qE '^DAYBREAK_SMTP_PORT=1025' "$ROOT/backend/.env" 2>/dev/null && ! port_open 1025; then
  echo "note: Mailpit is not running on :1025, so emails will wait and retry. Start it: docker compose start mail" >&2
fi
if grep -qE '^DAYBREAK_S3_ENDPOINT_URL=.+8333' "$ROOT/backend/.env" 2>/dev/null; then
  port_open 8333 || fail "S3 is not running on :8333. Run scripts/setup.sh (or: docker compose start)."
fi
if port_open "$PORT"; then
  fail "Port $PORT is already in use. Stop whatever is using it, or pick another: DAYBREAK_PORT=8020 $0"
fi
grep -qE '^OPENAI_API_KEY=.+' "$ROOT/.env" 2>/dev/null || echo "WARNING: OPENAI_API_KEY is not set in .env; building and review will fail." >&2
[ -f "$ROOT/web/dist/index.html" ] || echo "Note: the UI is not built, so only the API is served. Use scripts/start-frontend.sh, or run setup again." >&2

echo "Starting backend (API + Lanterns) on http://127.0.0.1:$PORT  (Ctrl+C to stop)"
cd "$ROOT/backend"
DAYBREAK_PORT="$PORT" exec uv run daybreak
