# Liberação e gate final

Este documento define o gate obrigatorio antes de publicar uma nova versao do GAW Finance.

## 1. Gate automatizado

Rode:

```bash
bash scripts/release_gate.sh
```

O gate executa:

- analise de vulnerabilidades em dependencias Python;
- `flake8`;
- `python manage.py check`;
- `python manage.py check --deploy`;
- verificacao de migrations pendentes;
- sintaxe dos scripts de operacao;
- suíte completa de testes.

O job de CI `lint-and-test` executa o mesmo gate antes do build e do deploy.

## 2. Requisitos antes do deploy

Confirme que:

- o gate passou no commit a ser publicado;
- a imagem sera publicada por commit SHA, nunca por `latest`;
- as senhas existem em `/srv/gaw_finance/secrets/` (`scripts/init_secrets.sh`);
- `DOMAIN=finance.gawsystems.com.br` no `.env.prod` (hosts, origens e URLs do MCP derivam dele);
- o DNS de `DOMAIN` aponta para a VPS;
- o servidor tem acesso ao GHCR.

## 3. Deploy

O CI publica a imagem com o SHA do commit; o deploy e manual, na VPS (ver `deploy.md`).

O `scripts/deploy.sh`:

1. confere `.env.prod`, senhas e imagem;
2. sobe banco, Redis e RabbitMQ;
3. cria backup do banco e media (menos na primeira instalacao);
4. roda migrations e `collectstatic` em um container isolado;
5. sobe app, mcp, Celery worker e Celery beat e espera ficarem saudaveis;
6. testa `/ready/`, `/login/`, `/mcp` sem token (401), os metadados OAuth e a API JWT desligada (404),
   por dentro e pelo endereco publico;
7. volta para a versao anterior se algo falhar.

## 4. Smoke test manual

Depois do deploy:

```bash
curl -fsS https://finance.gawsystems.com.br/ready/
curl -fsSI https://finance.gawsystems.com.br/login/
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://finance.gawsystems.com.br/mcp   # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://finance.gawsystems.com.br/api/v1/authentication/token/   # 404
curl -fsS https://finance.gawsystems.com.br/.well-known/oauth-protected-resource/mcp
```

Verifique tambem:

- login por e-mail;
- MFA;
- dashboard;
- criacao de uma saida de teste;
- consulta no banco se necessario.

## 5. Restore

Para validar o ultimo backup:

```bash
bash scripts/restore.sh backups/<timestamp>
```

Para restaurar em database temporaria:

```bash
bash scripts/restore.sh backups/<timestamp> --apply
```

O script nao substitui producao automaticamente. Apos validar a database temporaria, promova os dados manualmente.

## 6. Rollback

Em caso de falha:

1. verifique `bash scripts/compose.sh ps`;
2. verifique `bash scripts/compose.sh logs --tail 200 app` (e `mcp`);
3. se o problema for de imagem, publique de novo a versao anterior:

```bash
bash scripts/deploy.sh --image-tag <sha-anterior>
```

4. se o problema for de schema, trate como rollback de release separado. Nao faca rollback automatico de migrations sem plano de reversao.

## 7. Criterios de liberacao

A versao pode ser liberada apenas se:

- o gate final passou;
- o backup pre-deploy foi criado;
- migrations aplicaram sem erro;
- `/ready/` retornou `200`;
- `/login/` respondeu;
- Celery worker e beat estao saudaveis;
- o servico `mcp` esta saudavel e `/mcp` sem token responde `401`;
- nao ha vulnerabilidades conhecidas em dependencias Python;
- rollback foi testado ou o plano de rollback foi revisado.
