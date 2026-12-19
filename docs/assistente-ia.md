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
Traefik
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
- **Banco**: só tabelas **novas** (as da django-oauth-toolkit). Nenhuma tabela existente
  é alterada.

### Variáveis de ambiente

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

## Ferramentas (v1)

| Ferramenta | Permissão |
|---|---|
| Resumo do mês (saldo, entradas, saídas) | `finance:read` |
| Saldo por banco | `finance:read` |
| Listar entradas / saídas com filtros | `finance:read` |
| Gastos por categoria | `finance:read` |
| Progresso das metas | `finance:read` |
| Faturas e limite dos cartões | `finance:read` |
| Assinaturas | `finance:read` |
| Investimentos | `finance:read` |
| Listar bancos e categorias | `finance:read` |
| Lançar entrada | `finance:write` |
| Lançar saída | `finance:write` |

Escritas usam `register_inflow` / `register_outflow` (validação de dono, saldo atômico)
e geram evento de auditoria identificando a IA.

## Etapas

| # | Etapa | Status |
|---|---|---|
| 0 | Teste de viabilidade (OAuth + MCP mínimo, fluxo completo em localhost) | ✅ concluída |
| 1 | Servidor de autorização: tela de consentimento, MFA, 90 dias, auditoria | pendente |
| 2 | MCP: ferramentas de consulta + testes de isolamento entre usuários | pendente |
| 3 | MCP: lançar entrada/saída + checagem de `finance:write` | pendente |
| 4 | Aba Assistente de IA + "Minhas conexões" | pendente |
| 5 | Infra: serviço `mcp` no compose/stack, rotas Traefik, healthcheck | pendente |
| 6 | Teste real na VPS com Claude e ChatGPT | pendente |
| 7 | Documentação final | pendente |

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

### Pontos a resolver na etapa 1 (achados no teste)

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

## Limitações conhecidas

- Claude e ChatGPT conectam pela internet: só funcionam com o sistema publicado (HTTPS).
  Antes disso, testar com Claude Code local ou um túnel temporário.
- Plano gratuito do Claude: 1 conector personalizado. ChatGPT: conectores próprios via modo
  desenvolvedor; a disponibilidade de ferramentas de escrita varia por plano.
