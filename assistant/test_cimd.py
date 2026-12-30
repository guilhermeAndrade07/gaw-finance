from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from oauth2_provider.cimd import SafeMetadataFetcher, resolve_cimd_application
from oauth2_provider.models import get_application_model

CLAUDE_URL = 'https://claude.ai/oauth/mcp-oauth-client-metadata'
# Documento publicado pelo Claude em 2026-12-30.
CLAUDE_METADATA = {
    'client_id': CLAUDE_URL,
    'client_name': 'Claude',
    'client_uri': 'https://claude.ai',
    'redirect_uris': ['https://claude.ai/api/mcp/auth_callback'],
    'grant_types': [
        'authorization_code',
        'refresh_token',
        'urn:ietf:params:oauth:grant-type:jwt-bearer',
    ],
    'response_types': ['code'],
    'token_endpoint_auth_method': 'none',
}


class ClientMetadataTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def resolve(self, **changes):
        document = {**CLAUDE_METADATA, **changes}
        with mock.patch.object(SafeMetadataFetcher, 'fetch', return_value=(document, 3600)):
            return resolve_cimd_application(CLAUDE_URL, request=None)

    def test_claude_with_extra_grant_type_is_accepted(self):
        application = self.resolve()
        self.assertIsNotNone(application)
        self.assertEqual(application.name, 'Claude')
        self.assertEqual(application.authorization_grant_type, 'authorization-code')
        self.assertEqual(application.client_type, get_application_model().CLIENT_PUBLIC)

    def test_client_without_authorization_code_is_refused(self):
        self.assertIsNone(self.resolve(grant_types=['urn:ietf:params:oauth:grant-type:jwt-bearer']))

    def test_invalid_grant_types_are_refused(self):
        self.assertIsNone(self.resolve(grant_types='authorization_code'))

    def test_document_for_another_client_is_refused(self):
        self.assertIsNone(self.resolve(client_id='https://outro.example/cliente'))

    def test_extra_grant_type_stays_unavailable_at_the_token_endpoint(self):
        self.resolve()
        response = self.client.post('/oauth/token/', {
            'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
            'client_id': CLAUDE_URL,
            'assertion': 'x',
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'unsupported_grant_type')
