#!/bin/bash
# Publica uma versão na VPS (Docker Compose atrás do nginx).
#   bash scripts/deploy.sh --image-tag <commit-sha> [--local-only]
# --local-only: não testa o endereço público (primeira instalação, antes do nginx).
# -E: sem isso o "trap ... ERR" (rollback) não dispara dentro de funções.
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
GHCR_IMAGE="ghcr.io/guilhermeandrade07/gaw-finance"
IMAGE_TAG="${GAW_IMAGE_TAG:-}"
LOCAL_ONLY=false
IMAGE_ENV="${PROJECT_DIR}/.image.env"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --image-tag)
            IMAGE_TAG="${2:?ERROR: --image-tag requires a value.}"
            shift 2
            ;;
        --local-only)
            LOCAL_ONLY=true
            shift
            ;;
        *)
            echo "ERROR: Unknown argument: $1"
            exit 1
            ;;
    esac
done

cd "$PROJECT_DIR"

compose() {
    bash "${SCRIPT_DIR}/compose.sh" "$@"
}

env_value() {
    sed -n "s/^$1=//p" .env.prod | tail -n 1 | tr -d "\"'\r"
}

http_status() {
    curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$@" || true
}

# Um deploy por vez.
exec 9> "${PROJECT_DIR}/.deploy.lock"
if ! flock -n 9; then
    echo "ERROR: Another deploy is running."
    exit 1
fi

echo "=== Validating deployment preconditions ==="
if ! [[ "$IMAGE_TAG" =~ ^[0-9a-f]{40}$ ]]; then
    echo "ERROR: --image-tag must be the full commit SHA (40 characters)."
    exit 1
fi

if [ ! -f .env.prod ]; then
    echo "ERROR: .env.prod not found."
    exit 1
fi

DOMAIN="$(env_value DOMAIN)"
POSTGRES_USER="$(env_value POSTGRES_USER)"
POSTGRES_DB="$(env_value POSTGRES_DB)"
APP_PORT="$(env_value APP_PORT)"
MCP_PORT="$(env_value MCP_PORT)"
API_V1_ENABLED="$(env_value API_V1_ENABLED)"
APP_PORT="${APP_PORT:-8010}"
MCP_PORT="${MCP_PORT:-8011}"

for var in DOMAIN POSTGRES_USER POSTGRES_DB; do
    if [ -z "${!var}" ]; then
        echo "ERROR: $var is not set in .env.prod."
        exit 1
    fi
done

for secret in gaw_secret_key gaw_db_password gaw_rabbitmq_password gaw_rabbitmq.conf; do
    if [ ! -s "secrets/${secret}" ]; then
        echo "ERROR: secrets/${secret} not found. Run: bash scripts/init_secrets.sh"
        exit 1
    fi
done

IMAGE="${GHCR_IMAGE}:${IMAGE_TAG}"
if docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "Image already present: $IMAGE"
else
    docker pull "$IMAGE"
fi

PREVIOUS_ENV=""
if [ -f "$IMAGE_ENV" ]; then
    PREVIOUS_ENV="$(cat "$IMAGE_ENV")"
fi

APP_SERVICES=(app mcp celery_worker celery_beat)

# O celery_beat não tem healthcheck e o --wait do Compose falha com ele; por isso
# sobe à parte, e só conferimos que continua rodando.
start_app() {
    compose up -d --wait --wait-timeout 240 app mcp celery_worker
    compose up -d celery_beat
    sleep 5
    [ -n "$(compose ps -q --status running celery_beat)" ]
}

# Volta para a versão anterior. As migrações não são desfeitas; o backup feito
# antes delas está em backups/.
rollback() {
    # Falha dentro de $(...): deixa o rollback para o processo principal.
    [ "$BASH_SUBSHELL" -eq 0 ] || exit 1
    trap - ERR
    echo "ERROR: Deploy failed. Recent logs:"
    compose logs --tail 60 "${APP_SERVICES[@]}" || true
    if [ -n "$PREVIOUS_ENV" ]; then
        printf '%s\n' "$PREVIOUS_ENV" > "$IMAGE_ENV"
        echo "=== Rolling back to ${PREVIOUS_ENV#GAW_IMAGE=} ==="
        start_app || echo "ERROR: Rollback did not converge. Check: bash scripts/compose.sh ps"
    else
        echo "No previous version to roll back to."
    fi
    exit 1
}

printf 'GAW_IMAGE=%s\n' "$IMAGE" > "$IMAGE_ENV"
trap rollback ERR

echo "=== Starting database, cache and queue ==="
compose up -d --wait --wait-timeout 240 db redis rabbitmq

HAS_SCHEMA="$(compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
    "SELECT to_regclass('public.django_migrations') IS NOT NULL")"
if [ "$HAS_SCHEMA" = "f" ]; then
    echo "=== First installation: empty database, no backup needed ==="
else
    bash "${SCRIPT_DIR}/backup.sh"
fi

echo "=== Running migrations and collectstatic ==="
compose run --rm -T release

echo "=== Starting application ==="
start_app

smoke_fail() {
    echo "ERROR: Smoke test failed: $1"
    rollback
}

# $1 = endereço do app, $2 = endereço do mcp, demais = opções extras do curl.
smoke_tests() {
    local app="$1" mcp="$2"
    shift 2
    [ "$(http_status "$@" "$app/ready/")" = "200" ] || smoke_fail "/ready/ on $app"
    [ "$(http_status "$@" "$app/login/")" = "200" ] || smoke_fail "/login/ on $app"
    # Assistente de IA: no ar, protegido e anunciando o domínio certo.
    [ "$(http_status "$@" -X POST -H 'Content-Type: application/json' -d '{}' "$mcp/mcp")" = "401" ] \
        || smoke_fail "/mcp without token should be 401 on $mcp"
    curl -fsS --max-time 15 "$@" "$mcp/.well-known/oauth-protected-resource/mcp" \
        | grep -q "\"https://${DOMAIN}/mcp\"" || smoke_fail "MCP metadata on $mcp"
    curl -fsS --max-time 15 "$@" "$app/.well-known/oauth-authorization-server" \
        | grep -q "\"https://${DOMAIN}\"" || smoke_fail "OAuth metadata on $app"
    # API JWT: login sem MFA, tem que estar desligada salvo pedido explícito.
    if [ "${API_V1_ENABLED:-false}" != "true" ]; then
        [ "$(http_status "$@" -X POST -H 'Content-Type: application/json' -d '{}' "$app/api/v1/authentication/token/")" = "404" ] \
            || smoke_fail "JWT API should be 404 on $app"
    fi
}

echo "=== Smoke tests (local) ==="
smoke_tests "http://127.0.0.1:${APP_PORT}" "http://127.0.0.1:${MCP_PORT}" \
    -H "Host: ${DOMAIN}" -H 'X-Forwarded-Proto: https'

if [ "$LOCAL_ONLY" = false ]; then
    echo "=== Smoke tests (https://${DOMAIN}) ==="
    smoke_tests "https://${DOMAIN}" "https://${DOMAIN}"
fi

trap - ERR
echo "=== Deploy complete: ${IMAGE} ==="
compose ps
