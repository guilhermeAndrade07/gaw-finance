#!/bin/bash
# docker compose de produção com o .env.prod e a versão instalada (.image.env).
# Ex.: bash scripts/compose.sh ps | logs -f app | exec app python manage.py shell
set -euo pipefail

PROJECT_DIR="$(dirname "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)")"
cd "$PROJECT_DIR"

if [ ! -f .env.prod ]; then
    echo "ERROR: .env.prod not found in $PROJECT_DIR." >&2
    exit 1
fi

args=(--env-file .env.prod)
if [ -f .image.env ]; then
    args+=(--env-file .image.env)
fi

exec docker compose -f compose.prod.yml "${args[@]}" "$@"
