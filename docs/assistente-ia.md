# Assistente de IA (MCP)

Permite que o usuário conecte uma IA (Claude, ChatGPT, Cursor, VS Code e outras
compatíveis com MCP remoto + OAuth) à própria conta do GAW Finance para **consultar**
as finanças e **registrar entradas e saídas** conversando.

- Domínio: `https://finance.gawsystems.com.br`
- Link de conexão (o que o usuário cola na IA): `https://finance.gawsystems.com.br/mcp`

## Decisões

| Tema | Decisão |
|---|---|
| O que a IA pode fazer (v1) | Consultas + registrar **entradas** e **saídas**. Nada de editar/excluir. |
| Como conectar | Pelo **link** do MCP: a IA descobre o servidor de autorização, abre a tela do GAW Finance, o usuário faz login (com MFA) e autoriza. Sem copiar token. |
| Permissões | `finance:read` (consultar) e `finance:write` (registrar entradas/saídas). Na tela de autorização o usuário pode conceder só leitura. |
| Validade da conexão | **90 dias** a partir da autorização (limite absoluto). Access token de 1 h, refresh token rotacionado. |
| MFA | Obrigatório para **qualquer usuário** ao autorizar uma IA. |
| Quem vê a aba | Todos os usuários. |
| Banco do lançamento | Sempre informado pelo usuário: a IA pergunta se ele não disser, nunca assume o banco principal, e a resposta diz qual banco foi usado. |
| Lançamento repetido | Igual a outro de até 10 minutos atrás (mesmo banco, valor, descrição e, na saída, categoria): **não lança**, avisa e pergunta se quer lançar de novo. |
| Data do lançamento | Sempre a data/hora do momento (como nas telas). Sem lançamento retroativo. |

## Fluxo para o usuário

1. Abre a aba **Assistente de IA** e copia o link `https://finance.gawsystems.com.br/mcp`.
2. Na IA: *Adicionar conector* → cola o link → *Conectar*.
3. A IA abre o GAW Finance: login + MFA + tela "O *Claude* quer acessar sua conta" → **Autorizar**.
4. Volta para a IA, já conectada.
5. Em **Minhas conexões** (na aba) vê cada IA conectada e pode **Desconectar**.

## Arquitetura

```
IA do usuário
  │ 1. POST /mcp sem token → 401 + WWW-Authenticate (resource_metadata)
  │ 2. GET /.well-known/oauth-protected-resource/mcp → authorization_servers
  │ 3. GET /.well-known/oauth-authorization-server → endpoints, PKCE S256, CIMD, DCR
  │ 4. registra-se (CIMD ou DCR em /oauth/register/)
  │ 5. /oauth/authorize/ → login + MFA + consentimento → code (+ iss)
  │ 6. /oauth/token/ (PKCE + resource) → access/refresh token
  ▼
nginx da VPS (limite de 60 requisições/minuto por IP no MCP)
  ├─ /mcp e /.well-known/oauth-protected-resource*  → serviço "mcp" (uvicorn, SDK oficial)
  └─ /oauth/*, /.well-known/oauth-authorization-server, resto → app Django (gunicorn)
```

- **Servidor de autorização**: Django + `django-oauth-toolkit` (rotas em `/oauth/`,
  metadados RFC 8414 na raiz). Configuração em `OAUTH2_PROVIDER` (`app/settings.py`),
  com todos os gates `COMPLIANT_BCP_RFC9700_*` ligados.
- **Servidor MCP** (`assistant/mcp_server.py`): SDK oficial `mcp` 2.x (`MCPServer`),
  transporte Streamable HTTP *stateless*. Atua só como *resource server*: valida no
  banco o token emitido pelo Django (checksum SHA-256, validade, usuário ativo e
  **resource = URL do MCP**, RFC 8707) e chama os services do Django.
- **Banco**: só tabelas **novas** (as da django-oauth-toolkit e `assistant_assistantconnection`). Nenhuma tabela existente
  é alterada. Migrações do app `assistant`: `0001` (cria a tabela de conexões) e `0002` (adiciona a coluna
  opcional `last_used_at`).

### Variáveis de ambiente

Em produção são derivadas de `DOMAIN` (`.env.prod`) pelo `compose.prod.yml`; não precisam ser
definidas à mão.

| Variável | Produção | Desenvolvimento (padrão) |
|---|---|---|
| `GAW_PUBLIC_URL` | `https://finance.gawsystems.com.br` | `http://localhost:8000` |
| `MCP_RESOURCE_URL` | `https://finance.gawsystems.com.br/mcp` | `http://localhost:8001/mcp` |
| `MCP_ALLOWED_HOSTS` | `finance.gawsystems.com.br` | `localhost:*,127.0.0.1:*` |
| `MCP_ALLOWED_ORIGINS` | `https://finance.gawsystems.com.br` | `GAW_PUBLIC_URL` |

### Rodando localmente

```bash
python manage.py migrate                     # cria as tabelas do OAuth (só adiciona)
python manage.py runserver 8000              # servidor de autorização + sistema
uvicorn assistant.mcp_server:app --port 8001 # servidor MCP
claude mcp add --transport http gaw-finance http://localhost:8001/mcp
```

Com Docker: `docker compose up` sobe também o serviço `mcp` na porta 8001.

## Ferramentas (v1)

| Ferramenta | O que faz | Permissão |
|---|---|---|
| `resumo_financeiro` | Saldo total nos bancos, entradas/saídas/saldo do mês, total investido, assinaturas | `finance:read` |
| `saldo_por_banco` | Saldo atual de cada conta e o total | `finance:read` |
| `listar_entradas` | Entradas com filtros (mês/ano ou datas, banco, busca, limite) | `finance:read` |
| `listar_saidas` | Saídas com filtros (os mesmos + categoria ou sem categoria) | `finance:read` |
| `gastos_por_categoria` | Saídas do mês por categoria, com percentual | `finance:read` |
| `progresso_metas` | Metas do mês: meta, gasto, restante, percentual, status | `finance:read` |
| `cartoes_de_credito` | Limite, utilizado, disponível e faturas não pagas | `finance:read` |
| `assinaturas` | Assinaturas e total mensal das ativas | `finance:read` |
| `investimentos` | Ativos, valor atual e totais por tipo | `finance:read` |
| `listar_bancos_e_categorias` | Ids de bancos e categorias para os filtros | `finance:read` |
| `lancar_entrada` | Lança uma entrada num banco informado, com a data de hoje | `finance:write` |
| `lancar_saida` | Lança uma saída num banco informado (categoria opcional), com a data de hoje | `finance:write` |

Escritas usam `register_inflow` / `register_outflow` (validação de dono, saldo atômico,
saldo insuficiente) e geram evento de auditoria identificando a IA.

## Etapas

| # | Etapa | Status |
|---|---|---|
| 0 | Teste de viabilidade (OAuth + MCP mínimo, fluxo completo em localhost) | ✅ concluída |
| 1 | Servidor de autorização: tela de consentimento, MFA, 90 dias, auditoria | ✅ concluída |
| 2 | MCP: ferramentas de consulta + testes de isolamento entre usuários | ✅ concluída |
| 3 | MCP: lançar entrada/saída + checagem de `finance:write` | ✅ concluída |
| 4 | Aba Assistente de IA + "Minhas conexões" | ✅ concluída |
| 5 | Infra: serviço `mcp`, rotas públicas, healthcheck | ✅ concluída |
| 6 | Deploy na VPS e teste real | ✅ Claude; falta testar o ChatGPT |
| 7 | Documentação final | ✅ concluída |

As seções "Resultado da etapa" abaixo são o registro de cada fase, na época em que foi feita.

## Resultado da etapa 0

Fluxo completo simulado contra uma cópia do banco (25/25 verificações):

- descoberta: 401 com `resource_metadata`, metadados RFC 9728 e RFC 8414 corretos;
- registro dinâmico de cliente; `authorize` exige login;
- negar acesso → `access_denied`; autorizar → `code` + `iss` (RFC 9207), `state` preservado;
- PKCE errado recusado; troca correta devolve scopes pedidos e expiração de 1 h;
- MCP lista e executa a ferramenta com os dados do usuário certo;
- token falso, token de outro recurso, token revogado e refresh token reutilizado → recusados;
- refresh rotaciona o token e mantém o vínculo com o MCP (com ou sem `resource`);
- token "só leitura" recebe apenas `finance:read`.

### Pontos levantados no teste (resolvidos na etapa 1, exceto o 6)

1. **MFA perde o `next`**: o middleware de MFA redireciona para `/mfa/verify/` sem guardar a
   URL de autorização; após o MFA o usuário cairia no dashboard. Preservar o `next`.
2. **CSP `form-action 'self'`** bloqueia, no Chrome, o redirecionamento do botão *Autorizar*
   para `claude.ai`/`chatgpt.com`. A view de autorização precisa de CSP própria.
3. **Redirect URIs `http`** (aviso `oauth2_provider.W008`): necessários para clientes nativos
   (Claude Code, Cursor, VS Code usam `http://127.0.0.1:<porta>`). Restringir `http` **apenas a
   loopback** com validação própria.
4. **MFA para todos**: hoje o MFA só é exigido de staff/superuser; a tela de autorização deve
   exigir MFA de qualquer usuário.
5. **Limite absoluto de 90 dias**: o refresh token rotaciona; precisa de checagem pela data da
   autorização original.
6. **CIMD** só pode ser testado com URL HTTPS pública (etapa 6).

## Resultado da etapa 1

### O que foi feito

| Ponto | Solução |
|---|---|
| MFA perdia o `next` | `accounts/middleware.py` guarda a URL atual em `?next=` (só em GET) ao mandar para `/mfa/setup/` ou `/mfa/verify/`; as duas telas voltam para ela depois do código. O `next` é validado (`url_has_allowed_host_and_scheme`): só caminhos do próprio site. |
| MFA para todos | `AssistantAuthorizationView` (`assistant/views.py`) exige MFA configurado **e** verificado de qualquer usuário antes de mostrar o consentimento (desde a revisão de segurança antes do deploy, o `MFAMiddleware` também exige MFA de todo usuário no sistema inteiro, e a sessão e a verificação valem 48 h). |
| CSP bloqueava o *Autorizar* | A tela de consentimento envia CSP própria: igual à global, mas com `form-action 'self' <origem do redirect>`. As demais páginas mantêm `form-action 'self'`. Validado no Chromium com redirect para loopback. |
| Redirect `http` | `assistant/oauth.py`: `https` para qualquer host; `http` **só** para `127.0.0.1`, `[::1]` e `localhost`. Aplicado no registro dinâmico (`/oauth/register/`, recusa com `invalid_redirect_uri`) e na autorização (mesmo que um redirect `http` externo esteja no banco). O aviso `oauth2_provider.W008` foi silenciado com justificativa em `settings.py`. |
| Limite absoluto de 90 dias | Nova tabela `assistant_assistantconnection`: uma linha por autorização (família de refresh tokens), com `authorized_at` e `expires_at`. O refresh é recusado após o prazo (a família inteira é revogada) e nenhum access token renovado passa do prazo. |
| Tela de consentimento | Mostra a IA, a conta logada, o que ela poderá fazer, o prazo de 90 dias e para onde o usuário volta. Se a IA pedir escrita, há uma caixa (marcada) para conceder só leitura. `approval_prompt=auto` enviado pela IA é ignorado: o consentimento é sempre pedido. |
| Auditoria | Eventos `assistant.authorize.success` / `.denied`, `assistant.client.register` / `.register.rejected`, `assistant.redirect_uri.rejected` e `assistant.connection.expired`. |
| Abuso do registro aberto | `/oauth/register/` limitado a 20 registros por IP por hora (`AUTH_RATE_LIMITS['oauth_register']`). |

### Testes

- 27 testes automatizados em `assistant/tests.py` (MFA com retorno, CSP, escopos, recusa,
  política de redirect, registro dinâmico, limite de 90 dias, rotação).
- Fluxo ponta a ponta com Django + servidor MCP rodando sobre uma **cópia** do banco:
  19/19 verificações (descoberta, registro, login → MFA → consentimento, token só leitura,
  chamada da ferramenta, refresh e reuso recusado).
- Teste manual no Chromium: login → MFA → consentimento → *Autorizar* chega ao callback
  em `127.0.0.1` com `code`, `state` e `iss`.

## Resultado da etapa 2

### O que foi feito

- **`assistant/queries.py`**: as consultas, em funções síncronas que recebem o usuário do
  token e filtram só os dados dele. Ids vindos da IA (banco, categoria) são procurados
  dentro do usuário: id de outro usuário responde como "não encontrado". Nada escreve no banco.
- **`assistant/mcp_server.py`**: 10 ferramentas finas que chamam as consultas, todas marcadas
  como somente leitura (`readOnlyHint`). Parâmetros com descrição em português.
- **Formato**: JSON com valores em reais como número de 2 casas e datas ISO no fuso de
  São Paulo. Listas trazem `quantidade` e `total` de tudo que foi filtrado, mesmo quando
  cortadas pelo `limite` (padrão 50, máximo 200).
- **Erros**: entrada inválida (mês 13, data mal formatada, id inexistente) volta para a IA
  com a mensagem em português; qualquer outro erro chega só como erro genérico, sem detalhes.
- Saldo total = soma do saldo calculado de cada banco (mesmo valor do painel).
  Compras no cartão ficam em `cartoes_de_credito`, não em `listar_saidas`.

### Testes

- 27 testes em `assistant/test_mcp_tools.py`, chamando as ferramentas pelo próprio servidor MCP
  com dois usuários de dados idênticos:
  - nenhuma ferramenta devolve dado do outro usuário, e os números dos dois são iguais
    (prova de que nada é somado entre contas);
  - id de banco/categoria de outro usuário → "não encontrado";
  - valores de cada ferramenta, filtros, limite, datas no fuso local, erros de entrada;
  - verificação do token: usuário vem do token; token de outro recurso, expirado ou de
    usuário inativo é recusado.
- Ponta a ponta por HTTP (uvicorn + cliente MCP oficial) sobre uma **cópia** do banco:
  18/18 verificações (401 sem token, 10 ferramentas, execução de todas, erro com mensagem,
  isolamento entre dois usuários reais). Os números conferem com os do painel.

## Resultado da etapa 3

### O que foi feito

- **`assistant/entries.py`**: `create_inflow` / `create_outflow`. Validam o valor (maior que
  zero, até 2 casas) e a descrição (até 100 caracteres), procuram banco e categoria dentro do
  usuário e chamam `register_inflow` / `register_outflow`. Erros das regras do sistema
  (ex.: *Saldo insuficiente*) voltam para a IA com a mensagem original.
- **Permissão**: as ferramentas de lançamento conferem `finance:write` no token a cada
  chamada; conexão só leitura recebe uma mensagem explicando como reautorizar.
- **Banco obrigatório**: `banco_id` é parâmetro obrigatório, e a descrição da ferramenta
  manda a IA perguntar ao usuário em vez de escolher. A resposta traz o banco e o saldo
  atualizado dele.
- **Lançamento repetido**: se existir um igual dos últimos 10 minutos (inclusive feito pelas
  telas; descrição sem diferenciar maiúsculas), a ferramenta devolve
  `confirmacao_necessaria` com o lançamento existente e a mensagem *"Já foi lançada uma
  entrada igual a esta há N minutos…"*. Só lança com `confirmar_duplicado=true`, depois
  que o usuário confirmar.
- **Auditoria**: `register_inflow` / `register_outflow` ganharam os parâmetros opcionais
  `audit_description` e `audit_metadata` (as telas continuam iguais). Pelo assistente, o
  evento fica *"Entrada registrada pelo assistente de IA (Claude)."* com `source`, nome e
  `client_id` da IA e o id da conexão (também para tokens renovados).
- Anotações MCP: lançamentos marcados como não somente leitura e não destrutivos; as IAs
  costumam pedir confirmação ao usuário antes de executar.

### Testes

- 23 testes em `assistant/test_mcp_entries.py`: escopo só leitura recusado, banco obrigatório,
  saldo atualizado, auditoria (inclusive com token renovado e sem mudar a auditoria das
  telas), valores inválidos, saldo insuficiente, banco/categoria de outro usuário,
  duplicidade (confirmação, variações que não são duplicadas, janela de 10 minutos, lançamento
  feito pela tela, lançamento de outro usuário).
- Ponta a ponta por HTTP sobre uma **cópia** do banco: 13/13 verificações, e os eventos de
  auditoria conferidos.

## Resultado da etapa 4

### O que foi feito

- **Menu lateral**: item *Assistente de IA* (ícone `bot`), visível para todos os usuários, em `/assistant/`.
- **Conectar uma IA** (`assistant/templates/assistant/home.html`): link do MCP (`MCP_RESOURCE_URL`) com
  botão *Copiar* (`app/static/app/js/custom/copy_to_clipboard.js`, arquivo externo por causa do CSP),
  passo a passo, abas com instruções para Claude, ChatGPT e outras IAs, o que a IA pode fazer e
  exemplos de pedidos.
- **Minhas conexões**: IA, permissão (*Só consultar* / *Consultar e lançar*), data da conexão,
  **último uso**, validade e situação (*Ativa*, *Expirada*, *Desconectada*). Ativas primeiro; das
  inativas, só as 10 mais recentes.
- **Desconectar** (botão com confirmação em modal, `POST` com CSRF): `assistant.services.revoke_connection`
  marca `revoked_at`, revoga todos os refresh tokens da família e apaga os access tokens dela (inclusive
  os renovados): a IA perde o acesso na hora. Registra `assistant.connection.revoked`. Conexão de outro
  usuário responde 404.
- **Último uso**: coluna nova `last_used_at` em `assistant_assistantconnection` (migração `0002`, só
  adiciona). O servidor MCP atualiza ao validar o token, gravando no máximo a cada 5 minutos.
- **Defesa extra no MCP**: o verificador de token também recusa tokens de conexão desconectada ou expirada.

### Testes

- 16 testes em `assistant/test_assistant_page.py`: login obrigatório, item no menu, só as conexões do
  próprio usuário, permissão, situação, último uso, limite de inativas; desconectar (tokens revogados,
  MCP recusa na hora, refresh recusado, outras conexões intactas, repetição inofensiva, só `POST`,
  CSRF, conexão de outro usuário, anônimo); verificador (conexão desconectada/expirada, resolução de
  5 minutos do último uso, token renovado).
- Navegador (Chromium) sobre uma **cópia** do banco: tela no desktop e no celular, botão *Copiar*
  (conteúdo conferido na área de transferência), abas, modal e desconexão pelo clique, sem erros no console.

## Resultado da etapa 5

> Registro da época. Na etapa 6 o Swarm e o Traefik foram trocados por Docker Compose atrás do nginx
> da VPS (ver `deploy.md`); o domínio antigo não existe mais no DNS e ficou sem redirecionamento.

### O que foi feito

- **Domínio**: o sistema passa a ser `https://finance.gawsystems.com.br`. Traefik, `.env.prod` local,
  comando `create_owner_invite` e documentação ajustados. O domínio antigo
  (`gawfinance.gawsystems.com.br`, com e sem `www`) redireciona com 301 mantendo o caminho.
- **Serviço `mcp`** no `stack.yml`: mesma imagem do app, `entrypoint-mcp.sh` (carrega os segredos,
  espera o banco e inicia o Uvicorn na porta 8001), 2 réplicas de 0,25 CPU / 256 MB, atualização
  `start-first` com rollback automático, mesmas redes e segredos do app.
- **Variáveis**: `GAW_PUBLIC_URL`, `MCP_RESOURCE_URL`, `MCP_ALLOWED_HOSTS` e `MCP_ALLOWED_ORIGINS`
  derivadas de `DOMAIN` no app, no mcp, no Celery e no job de release. Em produção o Django recusa
  iniciar com URLs de localhost ou incoerentes.
- **Traefik**: rota do `mcp` (`/mcp` e `/.well-known/oauth-protected-resource*`, prioridade 100) com
  limite de 60 requisições/minuto por IP (rajada de 20, pelo `CF-Connecting-IP` da Cloudflare).
- **Healthcheck**: rota `/health` no servidor MCP (sem token, testa o banco, não exposta pelo Traefik).
- **Conexões com o banco**: o MCP roda fora do ciclo de requisição do Django; cada chamada agora
  descarta conexões velhas/quebradas antes e depois (`close_old_connections`). Sem isso, um restart
  do Postgres deixaria o MCP falhando até reiniciar o container.
- **Deploy** (`scripts/deploy.sh`): valida `DOMAIN` em `ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS`, espera o
  `mcp` 2/2, testa `/mcp` sem token (401) e os dois metadados OAuth com o domínio certo, e faz rollback
  do app e do mcp se algo falhar. CI envia também o `entrypoint-mcp.sh`; o gate confere sua sintaxe.
- **Docker local** (`docker-compose.yml`): serviço `mcp` na porta 8001.

### Testes

- 7 testes em `assistant/test_mcp_runtime.py`: `/health` (ok e banco fora, sem vazar detalhes), `/mcp`
  continua exigindo token, metadados públicos, `close_old_connections` antes e depois (inclusive em erro).
- Docker Compose num projeto isolado (`gawmcp-e2e`, volumes próprios removidos ao final; volumes
  existentes intocados): build da imagem, healthchecks saudáveis, descoberta OAuth, lançamento e
  consulta pelo MCP com token real, e **restart do Postgres** sem reiniciar o MCP (continuou funcionando).
- Traefik v3 com o `dynamic.yml` (adaptado para HTTP local): configuração carregada sem erros, cada rota
  no serviço certo, `/health` não exposto, redirecionamento 301 do domínio antigo, limite por IP (429 após
  a rajada, outro IP e as telas não afetados).
- `docker stack config` valida o `stack.yml`; `bash -n` nos scripts; validação de produção do `settings.py`
  conferida (recusa localhost/URLs incoerentes, aceita a configuração correta).

## Resultado da etapa 6

No ar desde 30/12/2026, em Docker Compose atrás do nginx da VPS.

- **Claude**: conectou, consultou e lançou uma entrada com sucesso.
- **Registro por CIMD**: o documento do Claude declara também o tipo `jwt-bearer`, que o sistema não oferece, e a
  django-oauth-toolkit recusava o documento inteiro (*Invalid client_id parameter value*). `assistant/cimd.py` ignora
  os tipos não suportados e mantém as demais proteções; testes em `assistant/test_cimd.py`.
- **ChatGPT**: ainda não testado.

## Limitações conhecidas

- Claude e ChatGPT conectam pela internet: só funcionam com o sistema publicado (HTTPS).
  Antes disso, testar com Claude Code local ou um túnel temporário.
- Plano gratuito do Claude: 1 conector personalizado. ChatGPT: conectores próprios via modo
  desenvolvedor; a disponibilidade de ferramentas de escrita varia por plano.
