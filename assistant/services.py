"""Conexões do assistente de IA: identificação pelo token, último uso e desconexão."""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from oauth2_provider.models import get_access_token_model, get_refresh_token_model

from auditing import actions
from auditing.services import record_audit_event

from .models import LAST_USED_RESOLUTION, AssistantConnection


def connection_for_access_token(access_token):
    """Conexão (autorização) a que pertence um access token, ou ``None``.

    O primeiro access token de uma autorização fica ligado ao refresh token emitido
    junto com ele; os renovados apontam para o refresh token consumido
    (``source_refresh_token``). Os dois carregam a ``token_family`` da conexão.
    """
    refresh_token = get_refresh_token_model().objects.filter(access_token=access_token).first()
    if refresh_token is None:
        refresh_token = access_token.source_refresh_token
    if refresh_token is None or refresh_token.token_family is None:
        return None
    return AssistantConnection.objects.filter(token_family=refresh_token.token_family).first()


def touch_last_used(connection, now=None):
    """Marca o uso da conexão, gravando no máximo uma vez por ``LAST_USED_RESOLUTION``."""
    now = now or timezone.now()
    if connection.last_used_at is not None and now - connection.last_used_at < LAST_USED_RESOLUTION:
        return
    AssistantConnection.objects.filter(pk=connection.pk).update(last_used_at=now)
    connection.last_used_at = now


def revoke_connection(*, user, connection, request=None):
    """Desconecta a IA na hora: marca a conexão e invalida todos os tokens dela.

    Retorna ``False`` se a conexão já estava desconectada.
    """
    if connection.user_id != user.pk:
        raise PermissionError('Conexão de outro usuário.')

    with transaction.atomic():
        locked = AssistantConnection.objects.select_for_update().get(pk=connection.pk)
        if locked.revoked_at is not None:
            return False
        locked.revoked_at = timezone.now()
        locked.save(update_fields=['revoked_at'])

        family = locked.token_family
        for refresh_token in get_refresh_token_model().objects.filter(token_family=family, revoked__isnull=True):
            refresh_token.revoke()  # também apaga o access token ligado a ele
        get_access_token_model().objects.filter(
            Q(source_refresh_token__token_family=family) | Q(refresh_token__token_family=family),
        ).delete()

        record_audit_event(
            action=actions.ASSISTANT_CONNECTION_REVOKED,
            user=user,
            resource_type='AssistantConnection',
            resource_id=locked.pk,
            description=f'Assistente de IA desconectado ({locked.application.name}).',
            metadata={'client_id': locked.application.client_id},
            request=request,
        )
    connection.revoked_at = locked.revoked_at
    return True
