# Arquitetura

## Diagrama de Arquitetura

```mermaid
graph TB
    Internet[Internet] --> Nginx[nginx da VPS<br/>TLS, limite do MCP]

    subgraph "Docker Compose (gaw_finance)"
        App[Django App<br/>Gunicorn]
        MCP[Servidor MCP<br/>Uvicorn]
        CeleryWorker[Celery Worker]
        CeleryBeat[Celery Beat]
        DB[(PostgreSQL 16)]
        Redis[(Redis 7)]
        RabbitMQ[(RabbitMQ 4)]
    end

    Nginx -->|127.0.0.1:8010| App
    Nginx -->|127.0.0.1:8011| MCP
    App --> DB
    App --> Redis
    App --> RabbitMQ
    MCP --> DB
    CeleryWorker --> DB
    CeleryWorker --> RabbitMQ
    CeleryBeat --> DB
    CeleryBeat --> RabbitMQ
```

## Topologia de Redes

| Rede | Tipo | Servicos | Proposito |
|---|---|---|---|
| `internal` | sem internet | todos | Banco, Redis e RabbitMQ so falam com o proprio sistema |
| `edge` | bridge | app, mcp, celery_worker, celery_beat | Portas em `127.0.0.1` para o nginx e saida para a internet |

## Fluxo de Uma Requisicao

```mermaid
sequenceDiagram
    participant U as Usuario
    participant T as nginx
    participant A as Django App
    participant DB as PostgreSQL
    participant R as Redis

    U->>T: HTTPS
    T->>A: HTTP em 127.0.0.1
    A->>DB: Query
    A->>R: Cache lookup
    A->>T: Response
    T->>U: HTTPS
```

## Celery Task Flow

```mermaid
sequenceDiagram
    participant A as Django App
    participant R as RabbitMQ
    participant W as Celery Worker
    participant RD as Redis
    participant DB as PostgreSQL

    A->>R: Envia task
    R->>W: Entrega task
    W->>DB: Processa (le/escrita)
    W->>RD: Salva resultado
    A->>RD: Consulta resultado
```

## Volumes e Persistencia

| Volume | Conteudo |
|---|---|
| `postgres_data` | Dados do PostgreSQL |
| `redis_data` | Persistencia do Redis |
| `rabbitmq_data` | Filas e mensagens do RabbitMQ |
| `media_data` | Arquivos de media do Django |
| `static_data` | Arquivos estaticos coletados |

Os certificados HTTPS ficam no próprio servidor, em `/etc/letsencrypt`, e não em um volume.
O DNS está na Cloudflare, com o proxy desligado (ver [Deploy](deploy.md#cloudflare)).

## Docker Secrets

| Secret | Uso |
|---|---|
| `gaw_secret_key` | Django SECRET_KEY |
| `gaw_db_password` | Senha do PostgreSQL |
| `gaw_rabbitmq_password` | Senha do RabbitMQ, lida pelo sistema |
| `gaw_rabbitmq.conf` | Usuário e senha padrão, lidos pelo RabbitMQ |

São arquivos em `secrets/`, gerados por `scripts/init_secrets.sh`.
