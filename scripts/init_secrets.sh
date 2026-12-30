#!/bin/bash
# Gera as senhas de produção em secrets/ (só as que ainda não existem).
# Nunca regrava: trocar a senha do banco aqui não troca a senha dentro do Postgres.
set -euo pipefail

PROJECT_DIR="$(dirname "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)")"
SECRETS_DIR="${PROJECT_DIR}/secrets"

# A pasta só abre para o dono; os arquivos precisam ser legíveis porque os
# containers os montam com usuários diferentes (app, postgres, rabbitmq).
mkdir -p "$SECRETS_DIR"
chmod 0700 "$SECRETS_DIR"

write_secret() {
    local file="${SECRETS_DIR}/$1"
    if [ -s "$file" ]; then
        echo "$1: já existe, mantido."
        return
    fi
    printf '%s' "$2" > "$file"
    chmod 0444 "$file"
    echo "$1: criado."
}

write_secret gaw_secret_key "$(openssl rand -hex 48)"
write_secret gaw_db_password "$(openssl rand -hex 32)"
write_secret gaw_rabbitmq_password "$(openssl rand -hex 32)"
write_secret gaw_rabbitmq.conf "default_user = gaw_app
default_pass = $(cat "${SECRETS_DIR}/gaw_rabbitmq_password")
"
