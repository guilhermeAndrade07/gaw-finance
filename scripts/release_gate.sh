#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

PYTHON="${PYTHON:-python}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    if [ -x "venv/Scripts/python.exe" ]; then
        PYTHON="venv/Scripts/python.exe"
    elif [ -x "venv/bin/python" ]; then
        PYTHON="venv/bin/python"
    fi
fi

export DJANGO_ENV="${DJANGO_ENV:-test}"
export SECRET_KEY="${SECRET_KEY:-test-key}"
export DEBUG="${DEBUG:-False}"

echo "=== Python dependencies audit ==="
# PYSEC-2026-4146 (PyJWT): ainda sem versão corrigida. Só afeta quem reutiliza o
# mesmo dict "options" entre chamadas de jwt.decode(); o projeto não chama o PyJWT
# diretamente e o simplejwt cria um dict novo a cada chamada. Remover este ignore
# quando o PyJWT publicar a correção.
#
# CVE-2026-137940 (Pillow): ainda sem versão corrigida. A falha está no ImageMath
# (divisão/módulo de INT32_MIN por -1 em imagens modo "I" vindas de TIFF). O projeto
# não usa Pillow diretamente; só o reportlab o usa para gerar PDFs, sem ImageMath, e
# o sistema não abre imagens enviadas por usuários. Remover este ignore quando o
# Pillow publicar a correção.
"$PYTHON" -m pip_audit -r requirements.txt --progress-spinner off \
    --ignore-vuln PYSEC-2026-4146 \
    --ignore-vuln CVE-2026-137940

echo "=== Python lint ==="
"$PYTHON" -m flake8 .

echo "=== Django checks ==="
"$PYTHON" manage.py check
"$PYTHON" manage.py check --deploy

echo "=== Migrations ==="
"$PYTHON" manage.py makemigrations --check --dry-run

echo "=== Shell syntax ==="
bash -n entrypoint.sh entrypoint-celery.sh entrypoint-release.sh entrypoint-mcp.sh \
    scripts/load_runtime_env.sh scripts/deploy.sh \
    scripts/backup.sh scripts/restore.sh

echo "=== Test suite ==="
"$PYTHON" manage.py test

echo "=== Release gate passed ==="
