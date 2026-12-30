# GAW Finance

Sistema de gestão financeira pessoal feito em Django: bancos, entradas, saídas, cartão de crédito, assinaturas, metas,
investimentos e relatórios em PDF. Também conecta com IAs, como o Claude, para consultar as finanças e fazer lançamentos
conversando.

## Rodar no computador

Com Docker (PostgreSQL, Redis, RabbitMQ, Celery e servidor MCP):

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec app python manage.py migrate
docker compose exec app python manage.py collectstatic --noinput
docker compose exec app python manage.py createsuperuser
```

Abra `http://localhost:8000/`. O MFA é configurado no primeiro acesso.

Sem Docker, com SQLite: veja [Desenvolvimento](docs/desenvolvimento.md).

## Testes

```bash
python manage.py test           # testes
flake8 .                        # estilo
bash scripts/release_gate.sh    # tudo o que o CI confere
```

## Produção

Docker Compose atrás do nginx da VPS. O CI publica a imagem a cada push na `main`; o deploy é manual:

```bash
bash scripts/deploy.sh --image-tag <sha-completo-do-commit>
```

## Documentação

| Documento | Para quem |
|---|---|
| [Manual de uso](docs/manual.md) | Quem usa o sistema |
| [Administração](docs/administracao.md) | Quem cuida das contas e da VPS |
| [Deploy](docs/deploy.md) | Publicar versões e instalar do zero |
| [Liberação](docs/liberacao.md) | Conferências antes e depois de publicar |
| [Desenvolvimento](docs/desenvolvimento.md) | Ambiente local, testes e comandos |
| [Arquitetura](docs/arquitetura.md) | Serviços, redes, volumes e senhas |
| [Apps](docs/apps.md) | O que há em cada parte do código |
| [Assistente de IA](docs/assistente-ia.md) | Conexão com IAs (MCP e OAuth) |
| [API](docs/api.md) | API REST, desligada em produção |

Para ler no navegador: `mkdocs serve -a localhost:8080`.
