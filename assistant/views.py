import json
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView
from oauth2_provider.views import AuthorizationView
from oauth2_provider.views.dynamic_client_registration import (
    DynamicClientRegistrationManagementView,
    DynamicClientRegistrationView,
)

from accounts.middleware import mfa_redirect_if_needed
from accounts.rate_limit import get_client_ip, is_rate_limited
from auditing import actions
from auditing.services import record_audit_event

from .models import AssistantConnection
from .oauth import disallowed_redirect_uris
from .services import revoke_connection

SCOPE_READ = 'finance:read'
SCOPE_WRITE = 'finance:write'


def _origin(uri):
    parts = urlsplit(uri or '')
    if parts.scheme in ('http', 'https') and parts.netloc:
        return f'{parts.scheme}://{parts.netloc}'
    return ''


class AssistantAuthorizationView(AuthorizationView):
    """Tela "<IA> quer acessar sua conta" do GAW Finance.

    Em relação à view padrão da django-oauth-toolkit:

    - exige MFA de **qualquer** usuário (não só staff) antes de mostrar o consentimento;
    - sempre pede consentimento: ignora ``approval_prompt=auto`` vindo do cliente;
    - deixa o usuário conceder só leitura quando a IA pede ``finance:write``;
    - envia uma CSP própria cujo ``form-action`` libera o destino do redirect
      (sem isso o Chrome bloqueia a volta para claude.ai/chatgpt.com);
    - registra autorização e recusa na auditoria.
    """

    template_name = 'assistant/authorize.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            response = mfa_redirect_if_needed(request)
            if response is not None:
                return response
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if 'approval_prompt' in request.GET:
            query = request.GET.copy()
            query.pop('approval_prompt')
            request.GET = query
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scopes = context.get('scopes') or []
        context['requests_write'] = SCOPE_WRITE in scopes
        context['connection_days'] = settings.ASSISTANT_CONNECTION_MAX_DAYS
        context['redirect_host'] = urlsplit(context.get('redirect_uri') or '').hostname or ''
        return context

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        redirect_uri = self.oauth2_data.get('redirect_uri') or self.request.POST.get('redirect_uri')
        response.headers['Content-Security-Policy'] = self._csp(_origin(redirect_uri))
        return response

    @staticmethod
    def _csp(redirect_origin):
        form_action = "form-action 'self'"
        if redirect_origin:
            form_action += f' {redirect_origin}'
        directives = [
            d for d in settings.CONTENT_SECURITY_POLICY.split('; ')
            if not d.startswith('form-action')
        ]
        directives.append(form_action)
        return '; '.join(directives)

    def form_valid(self, form):
        requested = form.cleaned_data.get('scope', '').split()
        allow = bool(form.cleaned_data.get('allow'))
        granted = [SCOPE_READ]
        if SCOPE_WRITE in requested and self.request.POST.get('grant_write'):
            granted.append(SCOPE_WRITE)
        form.cleaned_data['scope'] = ' '.join(granted)

        response = super().form_valid(form)
        self._audit(form, allow, granted, response)
        return response

    def _audit(self, form, allow, granted, response):
        location = response.get('Location', '') if hasattr(response, 'get') else ''
        query = parse_qs(urlsplit(location).query)
        succeeded = allow and 'code' in query and 'error' not in query
        client_id = form.cleaned_data.get('client_id', '')
        from oauth2_provider.models import get_application_model
        application = get_application_model().objects.filter(client_id=client_id).first()
        name = application.name if application else client_id
        record_audit_event(
            action=actions.ASSISTANT_AUTHORIZE_SUCCESS if succeeded else actions.ASSISTANT_AUTHORIZE_DENIED,
            user=self.request.user,
            resource_type='Application',
            resource_id=application.pk if application else '',
            description=(
                f'IA "{name}" autorizada ({", ".join(granted)}).' if succeeded
                else f'Acesso da IA "{name}" negado.'
            ),
            status='success' if succeeded else 'failure',
            metadata={
                'client_id': client_id,
                'scopes': granted if succeeded else [],
                'redirect_host': urlsplit(form.cleaned_data.get('redirect_uri', '')).hostname or '',
            },
            request=self.request,
        )


def _redirect_uri_error(request, uris):
    record_audit_event(
        action=actions.ASSISTANT_CLIENT_REGISTER_REJECTED,
        resource_type='Application',
        description='Registro de cliente recusado: redirect URI não permitido.',
        status='failure',
        metadata={'redirect_uris': [u[:300] for u in uris[:5]]},
        request=request,
    )
    return JsonResponse(
        {
            'error': 'invalid_redirect_uri',
            'error_description': (
                'redirect_uris devem usar https; http só é aceito para loopback '
                '(127.0.0.1, [::1] ou localhost).'
            ),
        },
        status=400,
    )


def _rejected_redirect_uris(request):
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return []  # a view da toolkit responde o erro de JSON
    uris = data.get('redirect_uris') if isinstance(data, dict) else None
    if not isinstance(uris, list) or not all(isinstance(u, str) for u in uris):
        return []
    return disallowed_redirect_uris(uris)


class AssistantClientRegistrationView(DynamicClientRegistrationView):
    """Registro dinâmico (RFC 7591) com a regra de redirect URI e limite de taxa."""

    def post(self, request, *args, **kwargs):
        if is_rate_limited('oauth_register', get_client_ip(request)):
            return JsonResponse(
                {'error': 'slow_down', 'error_description': 'Muitas tentativas. Tente novamente mais tarde.'},
                status=429,
            )
        rejected = _rejected_redirect_uris(request)
        if rejected:
            return _redirect_uri_error(request, rejected)

        response = super().post(request, *args, **kwargs)
        if response.status_code == 201:
            data = json.loads(response.content)
            record_audit_event(
                action=actions.ASSISTANT_CLIENT_REGISTER,
                resource_type='Application',
                resource_id=data.get('client_id', '')[:100],
                description=f'Cliente OAuth registrado: "{data.get("client_name", "")[:100]}".',
                metadata={'redirect_uris': data.get('redirect_uris', [])[:5]},
                request=request,
            )
        return response


class AssistantClientManagementView(DynamicClientRegistrationManagementView):
    """Gestão do cliente (RFC 7592) com a mesma regra de redirect URI."""

    def put(self, request, *args, **kwargs):
        rejected = _rejected_redirect_uris(request)
        if rejected:
            return _redirect_uri_error(request, rejected)
        return super().put(request, *args, **kwargs)


INACTIVE_CONNECTIONS_SHOWN = 10


class AssistantHomeView(LoginRequiredMixin, TemplateView):
    """Aba "Assistente de IA": link de conexão e "Minhas conexões"."""

    template_name = 'assistant/home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        connections = list(
            AssistantConnection.objects
            .filter(user=self.request.user)
            .select_related('application')
            .order_by('-authorized_at')
        )
        active = [c for c in connections if c.is_active]
        inactive = [c for c in connections if not c.is_active][:INACTIVE_CONNECTIONS_SHOWN]
        context.update({
            'mcp_url': settings.MCP_RESOURCE_URL,
            'active_connections': active,
            'inactive_connections': inactive,
            'connection_days': settings.ASSISTANT_CONNECTION_MAX_DAYS,
        })
        return context


@login_required
@require_POST
def assistant_connection_revoke(request, pk):
    connection = get_object_or_404(AssistantConnection.objects.select_related('application'), pk=pk, user=request.user)
    if revoke_connection(user=request.user, connection=connection, request=request):
        messages.success(request, f'{connection.application.name} foi desconectado. O acesso foi encerrado na hora.')
    else:
        messages.info(request, f'{connection.application.name} já estava desconectado.')
    return redirect('assistant_home')
