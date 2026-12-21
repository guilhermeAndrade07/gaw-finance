"""Regras do servidor de autorização OAuth do Assistente de IA.

Estende o validador da django-oauth-toolkit com:

- redirect URI ``http`` aceito **somente** para loopback (RFC 8252 §7.3), usado por
  clientes nativos (Claude Code, Cursor, VS Code); qualquer outro destino precisa
  ser ``https``;
- registro de cada autorização em :class:`AssistantConnection`;
- limite absoluto de ``ASSISTANT_CONNECTION_MAX_DAYS`` dias por conexão, contado
  da autorização original (o refresh token é rotacionado a cada uso, então a
  idade dele não serve para isso).
"""
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import Min
from django.utils import timezone
from oauth2_provider.models import get_refresh_token_model
from oauth2_provider.oauth2_validators import OAuth2Validator

from auditing import actions
from auditing.services import record_audit_event

from .models import AssistantConnection, connection_deadline

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS = frozenset({'127.0.0.1', '::1', 'localhost'})


def is_allowed_redirect_uri(uri):
    """``https`` para qualquer host; ``http`` apenas para loopback."""
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    scheme = (parts.scheme or '').lower()
    if scheme == 'https':
        return bool(parts.hostname)
    if scheme == 'http':
        return (parts.hostname or '').lower() in LOOPBACK_HOSTS
    return False


def disallowed_redirect_uris(uris):
    return [uri for uri in uris if not is_allowed_redirect_uri(uri)]


def connection_for_family(token_family):
    if token_family is None:
        return None
    return AssistantConnection.objects.filter(token_family=token_family).first()


def family_deadline(token_family):
    """Prazo final da conexão a que pertence a família de refresh tokens."""
    connection = connection_for_family(token_family)
    if connection is not None:
        return connection.expires_at
    # Tokens emitidos antes deste controle existir: usa o refresh token mais antigo
    # da família como data da autorização.
    if token_family is None:
        return None
    first_created = (
        get_refresh_token_model().objects
        .filter(token_family=token_family)
        .aggregate(first=Min('created'))['first']
    )
    return connection_deadline(first_created) if first_created else None


class AssistantOAuth2Validator(OAuth2Validator):

    def validate_redirect_uri(self, client_id, redirect_uri, request, *args, **kwargs):
        if not is_allowed_redirect_uri(redirect_uri):
            logger.warning('redirect_uri recusado (http fora de loopback ou esquema inválido)')
            record_audit_event(
                action=actions.ASSISTANT_REDIRECT_REJECTED,
                resource_type='Application',
                resource_id=client_id or '',
                description='Autorização recusada: redirect URI não permitido.',
                status='failure',
                metadata={'redirect_uri': (redirect_uri or '')[:300]},
            )
            return False
        return super().validate_redirect_uri(client_id, redirect_uri, request, *args, **kwargs)

    def _create_refresh_token(self, request, refresh_token_code, access_token, previous_refresh_token):
        refresh_token = super()._create_refresh_token(
            request, refresh_token_code, access_token, previous_refresh_token,
        )
        if previous_refresh_token is None and refresh_token.token_family is not None:
            # Primeiro par de tokens de uma autorização: nasce a conexão.
            now = timezone.now()
            AssistantConnection.objects.get_or_create(
                token_family=refresh_token.token_family,
                defaults={
                    'user': refresh_token.user,
                    'application': refresh_token.application,
                    'scope': access_token.scope if access_token else '',
                    'authorized_at': now,
                    'expires_at': connection_deadline(now),
                },
            )
        return refresh_token

    def _create_access_token(self, expires, request, token, source_refresh_token=None):
        # Um access token emitido por refresh nunca passa do prazo final da conexão.
        if source_refresh_token is not None:
            deadline = family_deadline(source_refresh_token.token_family)
            if deadline is not None and deadline < expires:
                expires = deadline
                token['expires_in'] = max(int((deadline - timezone.now()).total_seconds()), 0)
        return super()._create_access_token(expires, request, token, source_refresh_token)

    def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
        if not super().validate_refresh_token(refresh_token, client, request, *args, **kwargs):
            return False

        rt = request.refresh_token_instance
        connection = connection_for_family(rt.token_family)
        if connection is not None and connection.revoked_at is not None:
            return False

        deadline = family_deadline(rt.token_family)
        if deadline is not None and timezone.now() >= deadline:
            get_refresh_token_model().revoke_family(rt.token_family)
            record_audit_event(
                action=actions.ASSISTANT_CONNECTION_EXPIRED,
                user=rt.user,
                resource_type='AssistantConnection',
                resource_id=connection.pk if connection else '',
                description=(
                    f'Conexão da IA "{rt.application.name}" expirou (limite de '
                    f'{settings.ASSISTANT_CONNECTION_MAX_DAYS} dias); '
                    'é preciso autorizar de novo.'
                ),
                status='failure',
                metadata={'client_id': rt.application.client_id},
            )
            return False
        return True
