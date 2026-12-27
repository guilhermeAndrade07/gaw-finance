#!/bin/sh
set -eu

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
. "${PROJECT_DIR}/scripts/load_runtime_env.sh"

echo "Waiting for database..."
python manage.py wait_for_db --timeout 60

echo "Starting MCP server (uvicorn)..."
exec uvicorn assistant.mcp_server:app \
    --host 0.0.0.0 \
    --port 8001 \
    --proxy-headers \
    --forwarded-allow-ips '*' \
    --no-server-header \
    --timeout-graceful-shutdown 20 \
    --log-level "${UVICORN_LOG_LEVEL:-info}"
