"""Servidor MCP do GAW Finance.

Roda como serviço separado (ASGI), fora do Gunicorn:

    uvicorn assistant.mcp_server:app --host 0.0.0.0 --port 8001

O Django continua sendo o servidor de autorização OAuth (django-oauth-toolkit).
Aqui o MCP atua só como *resource server*: valida no banco os tokens emitidos
pelo Django e expõe as ferramentas.
"""
import hashlib
import os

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
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from oauth2_provider.models import get_access_token_model  # noqa: E402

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


@mcp.tool()
async def resumo_financeiro() -> dict:
    """Resumo financeiro do usuário: saldo total, entradas, saídas e saldo do mês atual."""
    def _run():
        from app.metrics import get_finance_metrics
        data = get_finance_metrics(_current_user())
        return {
            'saldo_total': data['total_balance'],
            'entradas_mes': data['inflows_month'],
            'saidas_mes': data['outflows_month'],
            'saldo_mes': data['balance_month'],
        }
    return await sync_to_async(_run, thread_sensitive=True)()


app = mcp.streamable_http_app(
    streamable_http_path='/mcp',
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=settings.MCP_ALLOWED_HOSTS,
        allowed_origins=settings.MCP_ALLOWED_ORIGINS,
    ),
)
