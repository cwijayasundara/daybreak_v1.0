#!/usr/bin/env bash
# Start the UI: the Vite dev server with hot reload. It proxies /api, /apps and /sdk to the backend, which
# must be running (scripts/start-backend.sh). The backend also serves a built copy of the UI on its own port.
#
#   scripts/start-frontend.sh    http://127.0.0.1:5173  (WEB_PORT to change; DAYBREAK_PORT must match the backend)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WEB_PORT="${WEB_PORT:-5173}"
API_PORT="${DAYBREAK_PORT:-8010}"
case "${1:-}" in
  -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
  "") ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac

cd "$ROOT/web"
if [ ! -d node_modules ]; then
  echo "Installing frontend dependencies..."
  if [ -f package-lock.json ]; then npm ci; else npm install; fi
fi
if ! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$API_PORT/api/users"; then
  echo "WARNING: no backend on :$API_PORT yet. Start it with scripts/start-backend.sh, or the UI cannot load data." >&2
fi
echo "Starting frontend on http://127.0.0.1:$WEB_PORT  (API proxied to :$API_PORT, Ctrl+C to stop)"
DAYBREAK_PORT="$API_PORT" exec npm run dev -- --host 127.0.0.1 --port "$WEB_PORT" --strictPort
