from django.contrib import admin
from django.urls import path, include
from django.contrib.auth import views as auth_views

from oauth2_provider import urls as oauth2_urls

from accounts.views import LoginView, admin_login_redirect
from assistant.views import (
    AssistantAuthorizationView,
    AssistantClientManagementView,
    AssistantClientRegistrationView,
)
from . import views


urlpatterns = [
    # Login do admin sempre pela tela do sistema (limite de tentativas, auditoria, MFA).
    path('admin/login/', admin_login_redirect, name='admin_login_redirect'),
    path('admin/', admin.site.urls),

    path('login/', LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    path('health/', views.health_check, name='health_check'),
    path('ready/', views.readiness_check, name='readiness_check'),

    path('', views.dashboard, name='dashboard'),
    path('dashboard/', views.dashboard, name='dashboard_alias'),
    path('api/expenses-by-month/', views.get_expenses_by_month, name='get_expenses_by_month'),

    path('', include('accounts.urls')),
    path('api/v1/', include('authentication.urls')),
    path('dj-celery-panel/', include('dj_celery_panel.urls')),

    # OAuth 2.1 (servidor de autorização do Assistente de IA / MCP)
    path('', include((oauth2_urls.metadata_urlpatterns, 'oauth2_provider'), namespace='oauth2_metadata')),
    # Versões do GAW Finance (MFA, consentimento, regra de redirect) têm precedência
    # sobre as views padrão da toolkit nas mesmas rotas.
    path('oauth/authorize/', AssistantAuthorizationView.as_view(), name='assistant_authorize'),
    path('oauth/register/', AssistantClientRegistrationView.as_view(), name='assistant_register'),
    path(
        'oauth/register/<str:client_id>/',
        AssistantClientManagementView.as_view(),
        name='assistant_register_management',
    ),
    path('oauth/', include((oauth2_urls.base_urlpatterns + oauth2_urls.dcr_urlpatterns, 'oauth2_provider'))),

    path('', include('banks.urls')),
    path('', include('categories.urls')),
    path('', include('inflows.urls')),
    path('', include('outflows.urls')),
    path('', include('transfers.urls')),
    path('', include('payment.urls')),
    path('', include('signatures.urls')),
    path('', include('investments.urls')),
    path('', include('reports.urls')),
    path('', include('goals.urls')),
    path('', include('assistant.urls')),
]
