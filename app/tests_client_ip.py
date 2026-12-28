"""IP real do cliente atrás de Cloudflare → Traefik (app/client_ip.py)."""
from unittest import mock

from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from accounts.rate_limit import get_client_ip as rate_limit_ip
from app.client_ip import CLOUDFLARE_NETWORKS, get_client_ip
from auditing.services import client_ip as audit_ip

CF_EDGE = '172.70.10.20'        # dentro de 172.64.0.0/13 (Cloudflare)
CF_EDGE_V6 = '2606:4700:10::ac43:1'
TRAEFIK = '10.0.1.5'            # REMOTE_ADDR visto pelo Django
REAL = '200.150.10.1'
FAKE = '1.2.3.4'


@override_settings(TRUSTED_PROXY_NETWORKS=CLOUDFLARE_NETWORKS)
class ClientIPBehindCloudflareTests(SimpleTestCase):
    def ip(self, xff=None, remote=TRAEFIK):
        meta = {'REMOTE_ADDR': remote}
        if xff is not None:
            meta['HTTP_X_FORWARDED_FOR'] = xff
        return get_client_ip(RequestFactory().get('/', **meta))

    def test_real_ip_via_cloudflare(self):
        # cliente → Cloudflare (acrescenta o cliente) → Traefik (acrescenta a borda da Cloudflare)
        self.assertEqual(self.ip(f'{REAL}, {CF_EDGE}'), REAL)

    def test_forged_left_values_are_ignored(self):
        self.assertEqual(self.ip(f'{FAKE}, {REAL}, {CF_EDGE}'), REAL)
        self.assertEqual(self.ip(f'{FAKE}, 9.9.9.9, {REAL}, {CF_EDGE}'), REAL)

    def test_cloudflare_ipv6_edge(self):
        self.assertEqual(self.ip(f'{FAKE}, {REAL}, {CF_EDGE_V6}'), REAL)

    def test_direct_access_without_cloudflare(self):
        # O Traefik descarta o X-Forwarded-For de origem não confiável e põe só o IP de quem conectou.
        self.assertEqual(self.ip(REAL), REAL)

    def test_client_cannot_pretend_to_be_cloudflare_to_pick_an_ip(self):
        # Mesmo listando IPs da Cloudflare à esquerda, o último salto não confiável vence.
        self.assertEqual(self.ip(f'{FAKE}, {CF_EDGE}, {REAL}'), REAL)

    def test_invalid_hop_stops_the_walk(self):
        self.assertEqual(self.ip(f'{FAKE}, lixo, {CF_EDGE}'), TRAEFIK)

    def test_without_forwarded_header_uses_remote_addr(self):
        self.assertEqual(self.ip(None, remote=REAL), REAL)

    def test_nothing_valid(self):
        self.assertIsNone(self.ip('lixo', remote=''))


@override_settings(TRUSTED_PROXY_NETWORKS=[])
class ClientIPWithoutTrustedProxiesTests(SimpleTestCase):
    def test_rightmost_hop_is_used(self):
        request = RequestFactory().get('/', HTTP_X_FORWARDED_FOR=f'{FAKE}, {REAL}', REMOTE_ADDR=TRAEFIK)
        self.assertEqual(get_client_ip(request), REAL)


@override_settings(TRUSTED_PROXY_NETWORKS=CLOUDFLARE_NETWORKS)
class ClientIPConsumersTests(TestCase):
    def test_rate_limit_and_audit_use_the_same_ip(self):
        request = RequestFactory().get('/', HTTP_X_FORWARDED_FOR=f'{FAKE}, {REAL}, {CF_EDGE}', REMOTE_ADDR=TRAEFIK)
        self.assertEqual(rate_limit_ip(request), REAL)
        self.assertEqual(audit_ip(request), REAL)

    def test_rate_limit_fallback_identifier(self):
        request = RequestFactory().get('/', REMOTE_ADDR='')
        self.assertEqual(rate_limit_ip(request), 'unknown')

    # Relógio parado: a contagem usa janelas fixas e recomeçaria se o teste cruzasse a virada.
    @mock.patch('accounts.rate_limit.time', **{'time.return_value': 1_800_000_000})
    def test_forged_ips_do_not_escape_login_limit(self, _clock):
        from django.core.cache import caches
        from django.urls import reverse
        caches['default'].clear()
        statuses = []
        for attempt in range(12):
            response = self.client.post(
                reverse('login'),
                {'email': f'pessoa{attempt}@exemplo.com', 'password': 'errada'},
                HTTP_X_FORWARDED_FOR=f'10.9.{attempt}.1, {REAL}, {CF_EDGE}',
                REMOTE_ADDR=TRAEFIK,
            )
            statuses.append(response.status_code)
        self.assertEqual(statuses[:10], [200] * 10)
        self.assertEqual(statuses[10:], [429, 429])
