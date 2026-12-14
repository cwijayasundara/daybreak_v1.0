#!/usr/bin/env bash
# Rotate DAYBREAK_SECRET_KEY (the key that encrypts stored webhook signing secrets) on a single host.
#
#   scripts/rotate-secret-key.sh            stage a new key, make it current, re-encrypt stored secrets, drop the old key
#   scripts/rotate-secret-key.sh --status   which key each stored secret is under (no changes)
#
# Stop the backend first: a running server holds the old key in memory. Signed webhooks keep working throughout,
# because every stored secret is re-encrypted before the old key is dropped. Key values are never printed.
# Several servers? Use the steps one by one (backend: uv run daybreak-secret-key --help) and restart all servers
# after "stage" and after "promote".
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${DAYBREAK_PORT:-8010}"
port_open() { nc -z 127.0.0.1 "$1" >/dev/null 2>&1; }
run() { (cd "$ROOT/backend" && uv run daybreak-secret-key "$@" --env-file "$ROOT/.env"); }

case "${1:-}" in
  -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
  --status) run status; exit 0 ;;
  "") ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac

[ -d "$ROOT/backend/.venv" ] || { echo "Backend not set up. Run scripts/setup.sh first." >&2; exit 1; }
if port_open "$PORT"; then
  echo "A backend is running on :$PORT. Stop it first (Ctrl+C in its terminal), then run this again." >&2
  exit 1
fi
if grep -qE '^DAYBREAK_DATABASE_URL=.+5433' "$ROOT/backend/.env" 2>/dev/null && ! port_open 5433; then
  echo "Postgres is not running on :5433. Start it: docker compose start" >&2
  exit 1
fi

echo "==> before"; run status
echo "==> stage";   run stage
echo "==> promote"; run promote
echo "==> re-encrypt stored secrets"; run reencrypt
echo "==> finish";  run finish
echo "==> after";   run status
echo
echo "Done. Start the backend again: scripts/start-backend.sh"
