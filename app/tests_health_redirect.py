"""O healthcheck do container chama /health/ e /ready/ por HTTP, sem passar pelo nginx."""
from django.test import TestCase, override_settings


@override_settings(SECURE_SSL_REDIRECT=True)
class HealthRedirectTests(TestCase):
    def test_health_checks_answer_over_http(self):
        for path in ('/health/', '/ready/'):
            with self.subTest(path=path):
                # /ready/ responde 503 quando o Redis não está no ar (caso do CI).
                self.assertIn(self.client.get(path).status_code, (200, 503))

    def test_other_pages_redirect_to_https(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response['Location'].startswith('https://'))
