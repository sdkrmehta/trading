#!/bin/sh
set -eu

export INTERNAL_API_PORT="${INTERNAL_API_PORT:-8000}"
export PORT="${PORT:-3000}"
export API_BASE_URL="${API_BASE_URL:-http://127.0.0.1:${INTERNAL_API_PORT}}"

cd /app/apps/api
/app/apps/api/.venv/bin/python -m app.core.preflight

exec /usr/bin/supervisord -c /app/docker/supervisord.conf
