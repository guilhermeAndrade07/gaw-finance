# Deploy

Produção roda em **Docker Compose** na VPS, atrás do **nginx** instalado no próprio servidor.
A VPS é compartilhada com outro sistema (`organization.gawsystems.com.br`): o nginx atende os
dois e cada um tem seus containers, banco e senhas.

```mermaid
flowchart LR
    Internet --> Nginx[nginx da VPS<br/>80/443, TLS]
    Nginx -->|/mcp e metadados MCP| MCP[mcp<br/>127.0.0.1:8011]
    Nginx -->|demais rotas| App[app<br/>127.0.0.1:8010]
    App --> DB[(Postgres)]
    MCP --> DB
    App --> Redis[(Redis)]
    App --> Rabbit[(RabbitMQ)]
    Celery[celery_worker / celery_beat] --> Rabbit
    Celery --> DB
```

Só o nginx escuta na internet. App e MCP escutam em `127.0.0.1`; banco, Redis e RabbitMQ ficam
numa rede interna, sem porta publicada e sem acesso à internet.

| Arquivo | Para que serve |
|---|---|
| `compose.prod.yml` | Serviços de produção |
| `deploy/nginx/finance.gawsystems.com.br.conf` | Site no nginx (TLS, limite do MCP, IP real) |
| `scripts/deploy.sh` | Publica uma versão, com backup, testes e volta automática |
| `scripts/compose.sh` | `docker compose` com as configurações de produção |
| `scripts/manage.sh` | `manage.py` de produção |
| `scripts/init_secrets.sh` | Gera as senhas (nunca regrava as existentes) |
| `scripts/backup.sh`, `scripts/restore.sh` | Backup e restauração |

## Publicar uma nova versão

1. Espere o CI da `main` ficar verde; ele publica a imagem com o SHA do commit.
2. Se `compose.prod.yml`, `scripts/`, `rabbitmq/` ou `deploy/` mudaram, copie-os para a VPS:

    ```bash
    scp -r compose.prod.yml scripts rabbitmq deploy root@<vps>:/srv/gaw_finance/
    ```

3. Na VPS:

    ```bash
    cd /srv/gaw_finance
    bash scripts/deploy.sh --image-tag <sha-completo-do-commit>
    ```

O script faz backup, roda as migrações, troca os containers e testa o site. Se algo falhar, volta
para a versão anterior; as migrações não são desfeitas (use o backup). O sistema fica fora do ar
por alguns segundos durante a troca.

## Primeira instalação

```bash
mkdir -p /srv/gaw_finance      # copie os arquivos do passo 2 acima para cá
cd /srv/gaw_finance
```

1. `.env.prod`:

    ```env
    DOMAIN=finance.gawsystems.com.br
    POSTGRES_DB=gaw_db
    POSTGRES_USER=gaw_db_user
    ```

2. Senhas e primeira subida, ainda sem endereço público:

    ```bash
    bash scripts/init_secrets.sh
    bash scripts/deploy.sh --image-tag <sha> --local-only
    ```

3. Certificado. O site completo só carrega com o certificado pronto; por isso o primeiro
   é emitido com um site mínimo na porta 80, que atende `/.well-known/acme-challenge/` a partir de
   `/var/www/letsencrypt`:

    ```bash
    cat > /etc/nginx/sites-available/gaw_finance <<'NGINX'
    server {
        listen 80;
        listen [::]:80;
        server_name finance.gawsystems.com.br;
        root /var/www/letsencrypt;
    }
    NGINX
    ln -sf /etc/nginx/sites-available/gaw_finance /etc/nginx/sites-enabled/gaw_finance
    nginx -t && systemctl reload nginx

    certbot certonly --webroot -w /var/www/letsencrypt -d finance.gawsystems.com.br \
        --deploy-hook "systemctl reload nginx"
    ```

4. Site no nginx (sempre `nginx -t` antes do reload, porque ele atende também o outro sistema):

    ```bash
    cp deploy/nginx/finance.gawsystems.com.br.conf /etc/nginx/sites-available/gaw_finance
    nginx -t && systemctl reload nginx
    ```

5. Superusuário: `bash scripts/manage.sh createsuperuser`. O MFA é configurado no primeiro acesso.

## Senhas

Ficam em `/srv/gaw_finance/secrets/` (pasta `0700`, só o root entra) e chegam aos containers em
`/run/secrets/`. Guarde uma cópia fora da VPS: sem a `gaw_secret_key` as sessões caem, e sem a
`gaw_db_password` o app não abre o banco.

## Dia a dia

```bash
bash scripts/compose.sh ps
bash scripts/compose.sh logs -f --tail 100 app
bash scripts/manage.sh showmigrations
bash scripts/backup.sh                      # backups/, guarda 30 dias
```

**Nunca** use `down -v`: o `-v` apaga os volumes, inclusive o banco.

## Cloudflare

O registro `finance` funciona com o proxy ligado ou desligado. Com o proxy **ligado**, use SSL/TLS
**Full (strict)**; o nginx reconhece os IPs da Cloudflare e recupera o IP real do visitante.
Não restrinja as portas 80/443 à Cloudflare no firewall enquanto o outro sistema usar a VPS sem proxy.

## CI/CD

`.github/workflows/deploy.yml`, a cada push na `main`: roda o gate, constrói a imagem e publica em
`ghcr.io/guilhermeandrade07/gaw-finance:<sha>`. O job de deploy está desligado. Para ligá-lo, cadastre
`SSH_HOST`, `SSH_USER` e `SSH_PRIVATE_KEY` no GitHub e remova o `false &&` da condição.
