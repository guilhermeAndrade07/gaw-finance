"""Leitura do documento público com que uma IA se identifica (CIMD).

O Claude declara, além de ``authorization_code`` e ``refresh_token``, tipos de
autorização que não oferecemos (``jwt-bearer``). A django-oauth-toolkit recusa o
documento inteiro nesse caso. A RFC 7591 (§2 e §3.2.1) deixa o servidor ignorar o que
não suporta; por isso ficamos só com os tipos que usamos. Nada novo passa a ser
aceito: os demais continuam recusados em ``/oauth/token/``.
"""
from oauth2_provider.cimd import SafeMetadataFetcher

SUPPORTED_GRANT_TYPES = ('authorization_code', 'refresh_token')


def keep_supported_grant_types(metadata):
    grant_types = metadata.get('grant_types')
    if not isinstance(grant_types, list) or 'authorization_code' not in grant_types:
        # Formato inválido ou sem o fluxo que usamos: a toolkit recusa.
        return metadata
    return {**metadata, 'grant_types': [g for g in SUPPORTED_GRANT_TYPES if g in grant_types]}


class AssistantMetadataFetcher(SafeMetadataFetcher):
    """Mesmas proteções da toolkit (só https, IP público, sem redirect, tamanho e tempo)."""

    def fetch(self, client_id):
        metadata, max_age = super().fetch(client_id)
        return keep_supported_grant_types(metadata), max_age
