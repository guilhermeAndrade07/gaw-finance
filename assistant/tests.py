import base64
import hashlib
import json
import secrets
from datetime import timedelta
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

import pyotp
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import get_access_token_model, get_application_model, get_refresh_token_model

from accounts.models import MFASetup
from auditing import actions
from auditing.models import AuditEvent

from .models import AssistantConnection
from .oauth import is_allowed_redirect_uri

Application = get_application_model()
AccessToken = get_access_token_model()
RefreshToken = get_refresh_token_model()

REDIRECT_URI = 'https://claude.ai/api/mcp/auth_callback'
LOOPBACK_REDIRECT = 'http://127.0.0.1/callback'


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return verifier, challenge


class OAuthTestMixin:
    def setUp(self):
        caches['default'].clear()
        self.user = User.objects.create_user(
            username='cliente', email='cliente@gawfinance.com', password='senha-forte-123',
        )
        self.app = Application.objects.create(
            name='Claude',
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=f'{REDIRECT_URI} {LOOPBACK_REDIRECT}',
            skip_authorization=False,
        )
        self.verifier, self.challenge = pkce_pair()

    def enable_mfa(self, user=None):
        user = user or self.user
        return MFASetup.objects.create(user=user, secret=pyotp.random_base32(), confirmed_at=timezone.now())

    def login_with_mfa(self, user=None):
        user = user or self.user
        self.client.force_login(user)
        if not MFASetup.objects.filter(user=user).exists():
            self.enable_mfa(user)
        session = self.client.session
        session['mfa_verified'] = True
        session['mfa_verified_user_id'] = user.pk
        session['mfa_verified_at'] = timezone.now().timestamp()
        session.save()

    def authorize_url(self, scope='finance:read finance:write', redirect_uri=REDIRECT_URI, **extra):
        params = {
            'response_type': 'code',
            'client_id': self.app.client_id,
            'redirect_uri': redirect_uri,
            'scope': scope,
            'state': 'xyz',
            'code_challenge': self.challenge,
            'code_challenge_method': 'S256',
            'resource': settings.MCP_RESOURCE_URL,
            **extra,
        }
        return f"{reverse('assistant_authorize')}?{urlencode(params)}"

    def consent_post_data(self, scope='finance:read finance:write', redirect_uri=REDIRECT_URI, allow=True,
                          grant_write=True):
        data = {
            'client_id': self.app.client_id,
            'redirect_uri': redirect_uri,
            'response_type': 'code',
            'scope': scope,
            'state': 'xyz',
            'code_challenge': self.challenge,
            'code_challenge_method': 'S256',
            'resource': settings.MCP_RESOURCE_URL,
        }
        if allow:
            data['allow'] = 'true'
        if grant_write:
            data['grant_write'] = '1'
        return data

    def get_code(self, **kwargs):
        response = self.client.post(self.authorize_url(), self.consent_post_data(**kwargs))
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response['Location']).query)
        return query['code'][0]

    def exchange_code(self, code, redirect_uri=REDIRECT_URI):
        response = self.client.post(reverse('oauth2_provider:token'), {
            'grant_type': 'authorization_code',
            'code': code,
            'redirect_uri': redirect_uri,
            'client_id': self.app.client_id,
            'code_verifier': self.verifier,
            'resource': settings.MCP_RESOURCE_URL,
        })
        return response

    def refresh(self, refresh_token):
        return self.client.post(reverse('oauth2_provider:token'), {
            'grant_type': 'refresh_token',
            'refresh_token': refresh_token,
            'client_id': self.app.client_id,
        })


class AuthorizationMFATests(OAuthTestMixin, TestCase):
    def test_anonymous_goes_to_login_keeping_authorize_url(self):
        url = self.authorize_url()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        location = urlsplit(response['Location'])
        self.assertEqual(location.path, reverse('login'))
        self.assertEqual(parse_qs(location.query)['next'][0], url)

    def test_regular_user_without_mfa_is_sent_to_setup_with_next(self):
        self.client.force_login(self.user)
        url = self.authorize_url()
        response = self.client.get(url)
        location = urlsplit(response['Location'])
        self.assertEqual(location.path, reverse('mfa_setup'))
        self.assertEqual(parse_qs(location.query)['next'][0], url)

    def test_regular_user_with_unverified_mfa_is_sent_to_verify_and_back(self):
        setup = self.enable_mfa()
        self.client.force_login(self.user)
        url = self.authorize_url()

        response = self.client.get(url)
        location = urlsplit(response['Location'])
        self.assertEqual(location.path, reverse('mfa_verify'))
        self.assertEqual(parse_qs(location.query)['next'][0], url)

        verify_url = response['Location']
        response = self.client.post(verify_url, {'code': pyotp.TOTP(setup.secret).now()})
        self.assertRedirects(response, url, fetch_redirect_response=False)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Claude quer acessar sua conta')

    def test_mfa_setup_then_continue_returns_to_authorize(self):
        self.client.force_login(self.user)
        url = self.authorize_url()
        setup_url = self.client.get(url)['Location']
        self.client.get(setup_url)  # gera o segredo
        setup = MFASetup.objects.get(user=self.user)

        response = self.client.post(setup_url, {'code': pyotp.TOTP(setup.secret).now()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['next_url'], url)

    def test_staff_middleware_also_preserves_next(self):
        self.user.is_staff = True
        self.user.save()
        self.enable_mfa()
        self.client.force_login(self.user)
        url = self.authorize_url()
        response = self.client.get(url)
        location = urlsplit(response['Location'])
        self.assertEqual(location.path, reverse('mfa_verify'))
        self.assertEqual(parse_qs(location.query)['next'][0], url)

    def test_mfa_verify_ignores_external_next(self):
        setup = self.enable_mfa()
        self.client.force_login(self.user)
        response = self.client.post(
            f"{reverse('mfa_verify')}?next=https://evil.example/roubo",
            {'code': pyotp.TOTP(setup.secret).now()},
        )
        self.assertRedirects(response, '/', fetch_redirect_response=False)


class ConsentScreenTests(OAuthTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.login_with_mfa()

    def test_consent_page_has_csp_allowing_redirect_origin(self):
        response = self.client.get(self.authorize_url())
        self.assertEqual(response.status_code, 200)
        csp = response['Content-Security-Policy']
        self.assertIn("form-action 'self' https://claude.ai", csp)
        self.assertEqual(csp.count('form-action'), 1)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertContains(response, 'Registrar entradas e saídas')
        self.assertContains(response, 'claude.ai')

    def test_loopback_redirect_origin_in_csp(self):
        response = self.client.get(self.authorize_url(redirect_uri='http://127.0.0.1:53682/callback'))
        self.assertEqual(response.status_code, 200)
        self.assertIn("form-action 'self' http://127.0.0.1:53682", response['Content-Security-Policy'])

    def test_other_pages_keep_default_csp(self):
        response = self.client.get(reverse('mfa_verify'))
        self.assertIn("form-action 'self'", response['Content-Security-Policy'])
        self.assertNotIn('claude.ai', response['Content-Security-Policy'])

    def test_read_only_request_does_not_show_write_option(self):
        response = self.client.get(self.authorize_url(scope='finance:read'))
        self.assertNotContains(response, 'grant_write')

    def test_approval_prompt_auto_is_ignored(self):
        code = self.get_code()
        self.assertEqual(self.exchange_code(code).status_code, 200)
        response = self.client.get(self.authorize_url(approval_prompt='auto'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'quer acessar sua conta')

    def test_allow_with_write_grants_both_scopes_and_audits(self):
        token = self.exchange_code(self.get_code()).json()
        self.assertEqual(set(token['scope'].split()), {'finance:read', 'finance:write'})
        self.assertEqual(token['expires_in'], 3600)
        event = AuditEvent.objects.get(action=actions.ASSISTANT_AUTHORIZE_SUCCESS)
        self.assertEqual(event.actor, self.user)
        self.assertEqual(event.metadata['redirect_host'], 'claude.ai')

    def test_unchecking_write_grants_read_only(self):
        token = self.exchange_code(self.get_code(grant_write=False)).json()
        self.assertEqual(token['scope'], 'finance:read')

    def test_write_cannot_be_granted_when_not_requested(self):
        code = self.get_code(scope='finance:read', grant_write=True)
        token = self.exchange_code(code).json()
        self.assertEqual(token['scope'], 'finance:read')

    def test_deny_redirects_with_access_denied_and_audits(self):
        response = self.client.post(self.authorize_url(), self.consent_post_data(allow=False))
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response['Location']).query)
        self.assertEqual(query['error'], ['access_denied'])
        self.assertEqual(query['state'], ['xyz'])
        self.assertTrue(AuditEvent.objects.filter(action=actions.ASSISTANT_AUTHORIZE_DENIED).exists())
        self.assertFalse(AssistantConnection.objects.exists())


class RedirectUriPolicyTests(OAuthTestMixin, TestCase):
    def test_policy_helper(self):
        self.assertTrue(is_allowed_redirect_uri('https://claude.ai/api/mcp/auth_callback'))
        self.assertTrue(is_allowed_redirect_uri('http://127.0.0.1:33418/'))
        self.assertTrue(is_allowed_redirect_uri('http://[::1]:8080/cb'))
        self.assertTrue(is_allowed_redirect_uri('http://localhost:6274/oauth/callback'))
        self.assertFalse(is_allowed_redirect_uri('http://evil.example/cb'))
        self.assertFalse(is_allowed_redirect_uri('http://127.0.0.1.evil.example/cb'))
        self.assertFalse(is_allowed_redirect_uri('javascript:alert(1)'))
        self.assertFalse(is_allowed_redirect_uri('ftp://claude.ai/x'))

    def register(self, redirect_uris):
        return self.client.post(
            reverse('assistant_register'),
            data=json.dumps({
                'client_name': 'Cliente de teste',
                'redirect_uris': redirect_uris,
                'grant_types': ['authorization_code', 'refresh_token'],
                'response_types': ['code'],
                'token_endpoint_auth_method': 'none',
            }),
            content_type='application/json',
        )

    def test_dcr_rejects_http_outside_loopback(self):
        count = Application.objects.count()
        response = self.register(['http://evil.example/callback'])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'invalid_redirect_uri')
        self.assertEqual(Application.objects.count(), count)
        self.assertTrue(AuditEvent.objects.filter(action=actions.ASSISTANT_CLIENT_REGISTER_REJECTED).exists())

    def test_dcr_accepts_https_and_loopback(self):
        response = self.register(['https://claude.ai/api/mcp/auth_callback'])
        self.assertEqual(response.status_code, 201)
        response = self.register(['http://127.0.0.1/callback'])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(AuditEvent.objects.filter(action=actions.ASSISTANT_CLIENT_REGISTER).count(), 2)

    # Relógio parado: a contagem zera a cada hora cheia, e o teste pode atravessá-la.
    @mock.patch('accounts.rate_limit.time', **{'time.return_value': 1_800_000_000})
    def test_dcr_is_rate_limited(self, _clock):
        statuses = [self.register(['https://claude.ai/cb']).status_code for _ in range(21)]
        self.assertEqual(statuses[-1], 429)

    def test_authorize_refuses_registered_non_loopback_http(self):
        # Mesmo que um redirect http "externo" tenha entrado no banco (admin, dado antigo),
        # a autorização não redireciona para ele.
        self.app.redirect_uris = 'http://evil.example/callback'
        self.app.save()
        self.login_with_mfa()
        response = self.client.get(self.authorize_url(redirect_uri='http://evil.example/callback'))
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('Location', response)
        self.assertTrue(AuditEvent.objects.filter(action=actions.ASSISTANT_REDIRECT_REJECTED).exists())


class ConnectionLifetimeTests(OAuthTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.login_with_mfa()
        self.tokens = self.exchange_code(self.get_code()).json()

    def test_authorization_creates_connection(self):
        connection = AssistantConnection.objects.get()
        self.assertEqual(connection.user, self.user)
        self.assertEqual(connection.application, self.app)
        self.assertEqual(set(connection.scope.split()), {'finance:read', 'finance:write'})
        delta = connection.expires_at - connection.authorized_at
        self.assertEqual(delta, timedelta(days=settings.ASSISTANT_CONNECTION_MAX_DAYS))

    def test_refresh_rotates_and_keeps_same_connection(self):
        response = self.refresh(self.tokens['refresh_token'])
        self.assertEqual(response.status_code, 200)
        new = response.json()
        self.assertNotEqual(new['refresh_token'], self.tokens['refresh_token'])
        self.assertEqual(AssistantConnection.objects.count(), 1)
        access = AccessToken.objects.get(token_checksum=hashlib.sha256(new['access_token'].encode()).hexdigest())
        self.assertTrue(access.allows_audience(settings.MCP_RESOURCE_URL))

    def test_refresh_after_absolute_limit_is_rejected(self):
        # Rotaciona algumas vezes: o limite conta da autorização original, não do último refresh.
        refresh_token = self.tokens['refresh_token']
        for _ in range(2):
            refresh_token = self.refresh(refresh_token).json()['refresh_token']

        AssistantConnection.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.refresh(refresh_token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'invalid_grant')
        self.assertFalse(RefreshToken.objects.filter(revoked__isnull=True).exists())
        self.assertFalse(AccessToken.objects.exists())
        self.assertTrue(AuditEvent.objects.filter(action=actions.ASSISTANT_CONNECTION_EXPIRED).exists())

    def test_access_token_never_outlives_connection(self):
        deadline = timezone.now() + timedelta(minutes=10)
        AssistantConnection.objects.update(expires_at=deadline)
        new = self.refresh(self.tokens['refresh_token']).json()
        self.assertLessEqual(new['expires_in'], 600)
        access = AccessToken.objects.get(token_checksum=hashlib.sha256(new['access_token'].encode()).hexdigest())
        self.assertLessEqual(access.expires, deadline)

    def test_revoked_connection_cannot_refresh(self):
        AssistantConnection.objects.update(revoked_at=timezone.now())
        response = self.refresh(self.tokens['refresh_token'])
        self.assertEqual(response.status_code, 400)

    def test_new_authorization_creates_separate_connection(self):
        self.verifier, self.challenge = pkce_pair()
        self.exchange_code(self.get_code(grant_write=False))
        self.assertEqual(AssistantConnection.objects.count(), 2)
