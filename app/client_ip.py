"""IP real do cliente atrás de Cloudflare → nginx.

O ``X-Forwarded-For`` é uma lista em que cada proxy acrescenta, **à direita**, o IP
de quem falou com ele. Os itens da esquerda vêm do próprio cliente e podem ser
forjados à vontade; por isso o primeiro item nunca é confiável.

O IP do cliente é o primeiro, lendo da direita para a esquerda, que **não** pertence
a um proxy de confiança (``TRUSTED_PROXY_NETWORKS``, em produção as faixas da
Cloudflare). Sem ``X-Forwarded-For`` (acesso direto, desenvolvimento) vale o
``REMOTE_ADDR``.

O nginx (``deploy/nginx/``) descarta o ``X-Forwarded-For`` recebido e envia só o IP
real: o do ``CF-Connecting-IP`` se a conexão veio da Cloudflare, ou o da própria
conexão. Mantenha a lista abaixo igual aos ``set_real_ip_from`` de lá.
"""
import ipaddress
from functools import lru_cache

from django.conf import settings

# https://www.cloudflare.com/ips/
CLOUDFLARE_NETWORKS = [
    '173.245.48.0/20',
    '103.21.244.0/22',
    '103.22.200.0/22',
    '103.31.4.0/22',
    '141.101.64.0/18',
    '108.162.192.0/18',
    '190.93.240.0/20',
    '188.114.96.0/20',
    '197.234.240.0/22',
    '198.41.128.0/17',
    '162.158.0.0/15',
    '104.16.0.0/13',
    '104.24.0.0/14',
    '172.64.0.0/13',
    '131.0.72.0/22',
    '2400:cb00::/32',
    '2606:4700::/32',
    '2803:f800::/32',
    '2405:b500::/32',
    '2405:8100::/32',
    '2a06:98c0::/29',
    '2c0f:f248::/32',
]


@lru_cache(maxsize=8)
def _networks(raw):
    return tuple(ipaddress.ip_network(net, strict=False) for net in raw)


def _parse(value):
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _is_trusted(ip, networks):
    return any(ip.version == net.version and ip in net for net in networks)


def get_client_ip(request):
    """IP do cliente como texto, ou ``None`` se não houver nenhum válido."""
    networks = _networks(tuple(getattr(settings, 'TRUSTED_PROXY_NETWORKS', ())))
    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')

    for hop in reversed(forwarded_for.split(',')):
        ip = _parse(hop)
        if ip is None:
            # Valor inválido: daqui para a esquerda nada é confiável.
            break
        if not _is_trusted(ip, networks):
            return str(ip)

    remote = _parse(request.META.get('REMOTE_ADDR') or '')
    return str(remote) if remote else None
