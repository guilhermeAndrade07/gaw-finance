#!/bin/bash
# manage.py em produção, com as senhas carregadas.
# Ex.: bash scripts/manage.sh showmigrations
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

tty=()
if [ ! -t 0 ]; then
    tty=(-T)
fi

exec bash "${SCRIPT_DIR}/compose.sh" exec ${tty[@]+"${tty[@]}"} app \
    sh -c '. ./scripts/load_runtime_env.sh && exec python manage.py "$@"' manage "$@"
