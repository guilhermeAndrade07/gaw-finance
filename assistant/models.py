from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from oauth2_provider.settings import oauth2_settings


def connection_deadline(start=None):
    start = start or timezone.now()
    return start + timedelta(days=settings.ASSISTANT_CONNECTION_MAX_DAYS)


class AssistantConnection(models.Model):
    """Uma IA conectada à conta do usuário (uma autorização OAuth).

    Cada autorização inicia uma família de refresh tokens (``token_family`` da
    django-oauth-toolkit). Como o refresh token é rotacionado a cada uso, a data
    da autorização original fica guardada aqui para impor o limite absoluto de
    ``ASSISTANT_CONNECTION_MAX_DAYS`` dias.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='assistant_connections',
    )
    application = models.ForeignKey(
        oauth2_settings.APPLICATION_MODEL,
        on_delete=models.CASCADE,
        related_name='assistant_connections',
    )
    token_family = models.UUIDField(unique=True)
    scope = models.TextField(blank=True)
    authorized_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-authorized_at']
        indexes = [
            models.Index(fields=['user', '-authorized_at'], name='assistant_conn_user_idx'),
        ]

    def __str__(self):
        return f'{self.application} → {self.user} ({self.authorized_at:%Y-%m-%d})'

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_active(self):
        return self.revoked_at is None and not self.is_expired
