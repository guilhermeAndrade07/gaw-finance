from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect, resolve_url
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from .models import MFASetup

MFA_VALIDITY = timedelta(
    hours=getattr(settings, 'MFA_VERIFICATION_VALIDITY_HOURS', 48),
)


def mfa_verification_is_valid(session, user_pk):
    """Retorna True quando a marca de MFA da sessão é do usuário e está dentro da janela de validade."""
    if not session.get('mfa_verified') or session.get('mfa_verified_user_id') != user_pk:
        return False

    verified_at = session.get('mfa_verified_at')
    if verified_at is None:
        # Marca criada antes do timestamp: continua válida nesta sessão.
        return True
    return timezone.now().timestamp() - verified_at <= MFA_VALIDITY.total_seconds()


def safe_next_url(request, default='/'):
    """URL de retorno (?next=) validada: só caminhos deste próprio site."""
    candidate = request.POST.get('next') or request.GET.get('next') or ''
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default


def redirect_to_mfa(request, view_name):
    """Redireciona para o setup/verificação de MFA guardando a URL atual em ?next=.

    Só preserva a URL em requisições GET: um POST interrompido não pode ser
    repetido por redirecionamento.
    """
    url = resolve_url(view_name)
    full_path = request.get_full_path()
    if request.method == 'GET' and full_path != '/':
        url = f'{url}?{urlencode({"next": full_path})}'
    return redirect(url)


def mfa_redirect_if_needed(request):
    """Resposta de redirecionamento quando o usuário ainda precisa configurar/verificar o MFA."""
    user = request.user
    setup = MFASetup.objects.filter(user=user, confirmed_at__isnull=False).first()
    if setup is None:
        return redirect_to_mfa(request, 'mfa_setup')
    if not mfa_verification_is_valid(request.session, user.pk):
        return redirect_to_mfa(request, 'mfa_verify')
    return None


class MFAMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        # MFA obrigatório para todo usuário autenticado (comum, staff e superusuário).
        if user and user.is_authenticated:
            path = request.path
            allowed_prefixes = ('/mfa/', '/logout/', '/static/', '/media/')

            if not path.startswith(allowed_prefixes):
                response = mfa_redirect_if_needed(request)
                if response is not None:
                    return response

        return self.get_response(request)
