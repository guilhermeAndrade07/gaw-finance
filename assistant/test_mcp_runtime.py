"""Testes de funcionamento do servidor MCP em produção (etapa 5): healthcheck e conexões com o banco."""
from unittest import mock

from asgiref.sync import async_to_sync
from django.test import TestCase
from starlette.testclient import TestClient

from assistant import mcp_server


class HealthRouteTests(TestCase):
    def setUp(self):
        self.client_http = TestClient(mcp_server.app, base_url='http://127.0.0.1:8001')

    def test_health_ok_without_token(self):
        response = self.client_http.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

    def test_health_reports_database_failure(self):
        with mock.patch.object(mcp_server, '_database_ok', side_effect=RuntimeError('db fora')):
            response = self.client_http.get('/health')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'error'})
        self.assertNotIn('db fora', response.text)

    def test_mcp_still_requires_token(self):
        response = self.client_http.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        self.assertEqual(response.status_code, 401)
        self.assertIn('resource_metadata', response.headers['www-authenticate'])

    def test_protected_resource_metadata_is_public(self):
        response = self.client_http.get('/.well-known/oauth-protected-resource/mcp')
        self.assertEqual(response.status_code, 200)
        self.assertIn('authorization_servers', response.json())


class DatabaseConnectionHygieneTests(TestCase):
    """Fora do ciclo de requisição do Django, cada chamada descarta conexões velhas."""

    def test_run_db_closes_old_connections_before_and_after(self):
        calls = []
        with mock.patch.object(mcp_server, 'close_old_connections', side_effect=lambda: calls.append('close')):
            result = async_to_sync(mcp_server.run_db)(lambda: calls.append('work') or 42)
        self.assertEqual(result, 42)
        self.assertEqual(calls, ['close', 'work', 'close'])

    def test_run_db_closes_even_when_call_fails(self):
        calls = []

        def boom():
            calls.append('work')
            raise ValueError('falhou')

        with mock.patch.object(mcp_server, 'close_old_connections', side_effect=lambda: calls.append('close')):
            with self.assertRaises(ValueError):
                async_to_sync(mcp_server.run_db)(boom)
        self.assertEqual(calls, ['close', 'work', 'close'])

    def test_token_verification_uses_run_db(self):
        with mock.patch.object(mcp_server, 'run_db', wraps=mcp_server.run_db) as wrapped:
            async_to_sync(mcp_server.DjangoOAuthTokenVerifier().verify_token)('inexistente')
        self.assertEqual(wrapped.call_count, 1)
