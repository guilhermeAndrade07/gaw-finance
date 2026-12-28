"""Testes da aba "Assistente de IA" e de "Minhas conexões" (etapa 4)."""

from accounts.testing import login_with_mfa
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assistant.mcp_server import DjangoOAuthTokenVerifier
from auditing import actions
from auditing.models import AuditEvent

from .models import LAST_USED_RESOLUTION, AssistantConnection
from .tests import AccessToken, Application, OAuthTestMixin, RefreshToken, pkce_pair


class AssistantPageTests(OAuthTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse('assistant_home')

    def connect(self, grant_write=True):
        """Faz o fluxo OAuth completo e devolve (tokens, conexão)."""
        self.verifier, self.challenge = pkce_pair()
        self.login_with_mfa()
        tokens = self.exchange_code(self.get_code(grant_write=grant_write)).json()
        return tokens, AssistantConnection.objects.latest('pk')

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])

    def test_regular_user_sees_page_link_and_menu(self):
        login_with_mfa(self.client, self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, settings.MCP_RESOURCE_URL)
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, 'Nenhuma IA conectada')
        self.assertContains(response, 'copy_to_clipboard.js')

    def test_sidebar_item_on_other_pages(self):
        login_with_mfa(self.client, self.user)
        self.assertContains(self.client.get(reverse('bank_list')), 'Assistente de IA')

    def test_lists_only_own_connections_with_details(self):
        self.connect(grant_write=True)
        self.connect(grant_write=False)
        other = User.objects.create_user(username='outro', password='senha-forte-123')
        other_app = Application.objects.create(
            name='IA do Outro', client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris='https://example.com/cb',
        )
        AssistantConnection.objects.create(
            user=other, application=other_app, token_family='00000000-0000-0000-0000-000000000001',
            scope='finance:read', expires_at=timezone.now() + timedelta(days=1),
        )

        response = self.client.get(self.url)
        self.assertEqual(len(response.context['active_connections']), 2)
        self.assertNotContains(response, 'IA do Outro')
        self.assertContains(response, 'Consultar e lançar')
        self.assertContains(response, 'Só consultar')
        self.assertContains(response, 'Ainda não usada')
        self.assertContains(response, 'Ativa', count=2)

    def test_status_and_last_used(self):
        _, connection = self.connect()
        AssistantConnection.objects.filter(pk=connection.pk).update(
            last_used_at=timezone.now() - timedelta(hours=2),
        )
        self.assertContains(self.client.get(self.url), 'há 2')

        AssistantConnection.objects.filter(pk=connection.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.client.get(self.url)
        self.assertEqual(response.context['active_connections'], [])
        self.assertContains(response, 'Expirada')
        self.assertContains(response, 'Nenhuma IA conectada')
        self.assertNotContains(response, 'data-bs-target="#revoke-')

    def test_inactive_connections_are_limited(self):
        for index in range(12):
            AssistantConnection.objects.create(
                user=self.user, application=self.app, token_family=f'00000000-0000-0000-0000-{index:012d}',
                scope='finance:read', expires_at=timezone.now() + timedelta(days=1), revoked_at=timezone.now(),
            )
        login_with_mfa(self.client, self.user)
        response = self.client.get(self.url)
        self.assertEqual(len(response.context['inactive_connections']), 10)
        self.assertContains(response, 'Desconectada', count=10)


class RevokeConnectionTests(OAuthTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.login_with_mfa()
        self.tokens = self.exchange_code(self.get_code()).json()
        self.connection = AssistantConnection.objects.get()
        self.revoke_url = reverse('assistant_connection_revoke', args=[self.connection.pk])

    def verify(self, raw):
        return DjangoOAuthTokenVerifier()._verify(raw)

    def test_revoke_ends_access_immediately(self):
        refreshed = self.refresh(self.tokens['refresh_token']).json()
        self.assertIsNotNone(self.verify(refreshed['access_token']))

        response = self.client.post(self.revoke_url, follow=True)
        self.assertRedirects(response, reverse('assistant_home'))
        self.assertContains(response, 'foi desconectado')
        self.assertContains(response, 'Desconectada')

        self.connection.refresh_from_db()
        self.assertIsNotNone(self.connection.revoked_at)
        self.assertFalse(AccessToken.objects.exists())
        self.assertFalse(RefreshToken.objects.filter(revoked__isnull=True).exists())
        self.assertIsNone(self.verify(self.tokens['access_token']))
        self.assertIsNone(self.verify(refreshed['access_token']))
        self.assertEqual(self.refresh(refreshed['refresh_token']).status_code, 400)

        event = AuditEvent.objects.get(action=actions.ASSISTANT_CONNECTION_REVOKED)
        self.assertEqual(event.resource_id, str(self.connection.pk))
        self.assertIn('Claude', event.description)

    def test_revoke_keeps_other_connections(self):
        self.verifier, self.challenge = pkce_pair()
        other_tokens = self.exchange_code(self.get_code()).json()
        self.client.post(self.revoke_url)
        self.assertIsNone(self.verify(self.tokens['access_token']))
        self.assertIsNotNone(self.verify(other_tokens['access_token']))

    def test_revoke_twice_is_harmless(self):
        self.client.post(self.revoke_url)
        response = self.client.post(self.revoke_url, follow=True)
        self.assertContains(response, 'já estava desconectado')
        self.assertEqual(AuditEvent.objects.filter(action=actions.ASSISTANT_CONNECTION_REVOKED).count(), 1)

    def test_revoke_requires_post(self):
        self.assertEqual(self.client.get(self.revoke_url).status_code, 405)
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.revoked_at)

    def test_revoke_requires_csrf(self):
        self.client.handler.enforce_csrf_checks = True
        self.assertEqual(self.client.post(self.revoke_url).status_code, 403)
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.revoked_at)

    def test_cannot_revoke_other_users_connection(self):
        intruder = User.objects.create_user(username='intruso', password='senha-forte-123')
        login_with_mfa(self.client, intruder)
        self.assertEqual(self.client.post(self.revoke_url).status_code, 404)
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.revoked_at)
        self.assertIsNotNone(self.verify(self.tokens['access_token']))

    def test_anonymous_cannot_revoke(self):
        self.client.logout()
        self.assertEqual(self.client.post(self.revoke_url).status_code, 302)
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.revoked_at)


class VerifierConnectionTests(OAuthTestMixin, TestCase):
    """O servidor MCP confere a conexão e registra o último uso."""

    def setUp(self):
        super().setUp()
        self.login_with_mfa()
        self.tokens = self.exchange_code(self.get_code()).json()
        self.connection = AssistantConnection.objects.get()

    def verify(self, raw=None):
        return DjangoOAuthTokenVerifier()._verify(raw or self.tokens['access_token'])

    def test_revoked_or_expired_connection_rejects_token(self):
        AssistantConnection.objects.update(revoked_at=timezone.now())
        self.assertIsNone(self.verify())
        AssistantConnection.objects.update(revoked_at=None, expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(self.verify())

    def test_last_used_is_recorded_with_resolution(self):
        self.assertIsNone(self.connection.last_used_at)
        start = timezone.now()
        with mock.patch('assistant.services.timezone.now', return_value=start):
            self.verify()
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.last_used_at, start)

        soon = start + LAST_USED_RESOLUTION - timedelta(seconds=1)
        with mock.patch('assistant.services.timezone.now', return_value=soon):
            self.verify()
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.last_used_at, start)

        later = start + LAST_USED_RESOLUTION
        with mock.patch('assistant.services.timezone.now', return_value=later):
            self.verify()
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.last_used_at, later)

    def test_refreshed_token_updates_same_connection(self):
        refreshed = self.refresh(self.tokens['refresh_token']).json()
        self.verify(refreshed['access_token'])
        self.connection.refresh_from_db()
        self.assertIsNotNone(self.connection.last_used_at)
