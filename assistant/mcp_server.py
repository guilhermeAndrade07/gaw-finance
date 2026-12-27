"""Servidor MCP do GAW Finance.

Roda como serviço separado (ASGI), fora do Gunicorn:

    uvicorn assistant.mcp_server:app --host 0.0.0.0 --port 8001

O Django continua sendo o servidor de autorização OAuth (django-oauth-toolkit).
Aqui o MCP atua só como *resource server*: valida no banco os tokens emitidos
pelo Django e expõe as ferramentas.
"""
import hashlib
import os
from typing import Annotated

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'app.settings')
django.setup()

from asgiref.sync import sync_to_async  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from mcp.server.auth.middleware.auth_context import get_access_token  # noqa: E402
from mcp.server.auth.provider import AccessToken  # noqa: E402
from mcp.server.auth.settings import AuthSettings  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from mcp_types import ToolAnnotations  # noqa: E402
from oauth2_provider.models import get_access_token_model  # noqa: E402
from pydantic import Field  # noqa: E402

from assistant import queries  # noqa: E402

SCOPE_READ = 'finance:read'
SCOPE_WRITE = 'finance:write'


class DjangoOAuthTokenVerifier:
    """Valida tokens de acesso emitidos pela django-oauth-toolkit."""

    async def verify_token(self, token: str) -> AccessToken | None:
        return await sync_to_async(self._verify, thread_sensitive=True)(token)

    def _verify(self, token: str) -> AccessToken | None:
        checksum = hashlib.sha256(token.encode('utf-8')).hexdigest()
        access_token = (
            get_access_token_model().objects
            .select_related('application', 'user')
            .filter(token_checksum=checksum)
            .first()
        )
        if access_token is None or not access_token.is_valid():
            return None
        if access_token.user is None or not access_token.user.is_active:
            return None
        # RFC 8707: o token precisa ter sido emitido para ESTE servidor MCP.
        if not access_token.resource or not access_token.allows_audience(settings.MCP_RESOURCE_URL):
            return None
        return AccessToken(
            token=token,
            client_id=access_token.application.client_id,
            scopes=access_token.scope.split(),
            expires_at=int(access_token.expires.timestamp()),
            resource=settings.MCP_RESOURCE_URL,
            subject=str(access_token.user_id),
        )


def _current_user():
    token = get_access_token()
    if token is None or token.subject is None:
        raise PermissionError('Token de acesso ausente.')
    return get_user_model().objects.get(pk=int(token.subject), is_active=True)


mcp = MCPServer(
    name='gaw-finance',
    title='GAW Finance',
    instructions=(
        'Ferramentas para consultar as finanças pessoais do usuário no GAW Finance '
        'e registrar entradas e saídas. Valores em reais (BRL).'
    ),
    token_verifier=DjangoOAuthTokenVerifier(),
    auth=AuthSettings(
        issuer_url=settings.GAW_PUBLIC_URL,
        resource_server_url=settings.MCP_RESOURCE_URL,
        required_scopes=[SCOPE_READ],
        scopes_supported=[SCOPE_READ, SCOPE_WRITE],
        validate_token_resource=True,
    ),
)


READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

Mes = Annotated[int | None, Field(description='Mês de 1 a 12. Padrão: mês atual.')]
Ano = Annotated[int | None, Field(description='Ano com 4 dígitos. Padrão: ano atual.')]


async def _run_query(query, **kwargs):
    """Executa uma consulta de ``assistant.queries`` para o usuário do token."""
    def _run():
        try:
            return query(_current_user(), **kwargs)
        except queries.QueryError as exc:
            raise ToolError(str(exc)) from exc
    return await sync_to_async(_run, thread_sensitive=True)()


@mcp.tool(annotations=READ_ONLY)
async def resumo_financeiro(mes: Mes = None, ano: Ano = None) -> dict:
    """Resumo financeiro: saldo total nos bancos, entradas, saídas e saldo do mês,
    total investido e custo mensal das assinaturas ativas."""
    return await _run_query(queries.financial_summary, mes=mes, ano=ano)


@mcp.tool(annotations=READ_ONLY)
async def saldo_por_banco() -> dict:
    """Saldo atual de cada conta bancária do usuário e o saldo total."""
    return await _run_query(queries.bank_balances)


@mcp.tool(annotations=READ_ONLY)
async def listar_entradas(
    mes: Mes = None,
    ano: Ano = None,
    data_inicio: Annotated[str | None, Field(description='Início do período (AAAA-MM-DD). Não combine com mes/ano.')] = None,
    data_fim: Annotated[str | None, Field(description='Fim do período (AAAA-MM-DD), inclusive.')] = None,
    banco_id: Annotated[int | None, Field(description='Filtra por banco (id de listar_bancos_e_categorias).')] = None,
    busca: Annotated[str | None, Field(description='Texto contido na descrição.')] = None,
    limite: Annotated[int | None, Field(description='Máximo de itens (padrão 50, máximo 200).')] = None,
) -> dict:
    """Lista as entradas (receitas) do usuário, da mais recente para a mais antiga.
    Sem período informado, usa o mês atual. Traz a quantidade e o total de todas as
    entradas filtradas, mesmo quando a lista é cortada pelo limite."""
    return await _run_query(
        queries.list_inflows, mes=mes, ano=ano, data_inicio=data_inicio, data_fim=data_fim,
        banco_id=banco_id, busca=busca, limite=limite,
    )


@mcp.tool(annotations=READ_ONLY)
async def listar_saidas(
    mes: Mes = None,
    ano: Ano = None,
    data_inicio: Annotated[str | None, Field(description='Início do período (AAAA-MM-DD). Não combine com mes/ano.')] = None,
    data_fim: Annotated[str | None, Field(description='Fim do período (AAAA-MM-DD), inclusive.')] = None,
    banco_id: Annotated[int | None, Field(description='Filtra por banco (id de listar_bancos_e_categorias).')] = None,
    categoria_id: Annotated[int | None, Field(description='Filtra por categoria (id de listar_bancos_e_categorias).')] = None,
    sem_categoria: Annotated[bool, Field(description='Só saídas sem categoria.')] = False,
    busca: Annotated[str | None, Field(description='Texto contido na descrição.')] = None,
    limite: Annotated[int | None, Field(description='Máximo de itens (padrão 50, máximo 200).')] = None,
) -> dict:
    """Lista as saídas (despesas) do usuário, da mais recente para a mais antiga.
    Sem período informado, usa o mês atual. Traz a quantidade e o total de todas as
    saídas filtradas, mesmo quando a lista é cortada pelo limite. Compras no cartão de
    crédito não aparecem aqui: veja cartoes_de_credito."""
    return await _run_query(
        queries.list_outflows, mes=mes, ano=ano, data_inicio=data_inicio, data_fim=data_fim,
        banco_id=banco_id, categoria_id=categoria_id, sem_categoria=sem_categoria,
        busca=busca, limite=limite,
    )


@mcp.tool(annotations=READ_ONLY)
async def gastos_por_categoria(mes: Mes = None, ano: Ano = None) -> dict:
    """Total de saídas do mês agrupado por categoria, do maior para o menor, com o
    percentual de cada uma."""
    return await _run_query(queries.expenses_by_category, mes=mes, ano=ano)


@mcp.tool(annotations=READ_ONLY)
async def progresso_metas(mes: Mes = None, ano: Ano = None) -> dict:
    """Metas de gasto do mês por categoria: valor da meta, quanto já foi gasto,
    quanto resta, percentual e status (ok, atencao, estourada)."""
    return await _run_query(queries.goals_progress, mes=mes, ano=ano)


@mcp.tool(annotations=READ_ONLY)
async def cartoes_de_credito(
    incluir_inativos: Annotated[bool, Field(description='Inclui cartões desativados.')] = False,
) -> dict:
    """Cartões de crédito: limite, valor utilizado (compras não pagas), limite
    disponível, dias de fechamento/vencimento e faturas ainda não pagas."""
    return await _run_query(queries.credit_cards, incluir_inativos=incluir_inativos)


@mcp.tool(annotations=READ_ONLY)
async def assinaturas(
    incluir_inativas: Annotated[bool, Field(description='Inclui assinaturas canceladas.')] = False,
) -> dict:
    """Assinaturas recorrentes (streaming, serviços etc.): valor, dia de cobrança,
    cartão e categoria, e o total mensal das ativas."""
    return await _run_query(queries.signatures, incluir_inativas=incluir_inativas)


@mcp.tool(annotations=READ_ONLY)
async def investimentos(
    incluir_inativos: Annotated[bool, Field(description='Inclui investimentos encerrados.')] = False,
) -> dict:
    """Investimentos: valor atual de cada ativo, tipo, banco, vencimento, liquidez e
    rentabilidade esperada, com totais por tipo."""
    return await _run_query(queries.investments, incluir_inativos=incluir_inativos)


@mcp.tool(annotations=READ_ONLY)
async def listar_bancos_e_categorias() -> dict:
    """Bancos e categorias do usuário com seus ids, para usar nos filtros das outras
    ferramentas."""
    return await _run_query(queries.banks_and_categories)


app = mcp.streamable_http_app(
    streamable_http_path='/mcp',
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=settings.MCP_ALLOWED_HOSTS,
        allowed_origins=settings.MCP_ALLOWED_ORIGINS,
    ),
)
