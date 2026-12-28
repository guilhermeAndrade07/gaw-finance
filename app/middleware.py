from django.conf import settings
from django.http import JsonResponse


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Content-Security-Policy', settings.CONTENT_SECURITY_POLICY)
        response.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin')
        response.headers.setdefault('Cross-Origin-Resource-Policy', 'same-origin')
        response.headers.setdefault('Permissions-Policy', settings.PERMISSIONS_POLICY)
        return response


class ApiV1GateMiddleware:
    """Desliga a API JWT (/api/v1/*) quando API_V1_ENABLED é falso.

    O login JWT pede só usuário e senha, sem MFA. Em produção ninguém usa essa API
    (as telas usam sessão e o assistente de IA usa OAuth), então ela fica desligada
    e responde 404 como se não existisse. Religar: API_V1_ENABLED=true.
    """

    PREFIX = '/api/v1/'

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not settings.API_V1_ENABLED and request.path_info.startswith(self.PREFIX):
            return JsonResponse({'detail': 'Não encontrado.'}, status=404)
        return self.get_response(request)
