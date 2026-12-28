"""Apoio para testes: entrar com um usuário que já passou pelo MFA.

O MFA é obrigatório para todo usuário (accounts.middleware.MFAMiddleware). Testes que
não são sobre o MFA usam login_with_mfa no lugar de client.force_login.
"""
import pyotp
from django.utils import timezone

from .models import MFASetup


def login_with_mfa(client, user):
    """Faz o login e marca a sessão como verificada no MFA, com autenticador confirmado."""
    MFASetup.objects.get_or_create(
        user=user,
        defaults={'secret': pyotp.random_base32(), 'confirmed_at': timezone.now()},
    )
    client.force_login(user)
    session = client.session
    session['mfa_verified'] = True
    session['mfa_verified_user_id'] = user.pk
    session['mfa_verified_at'] = timezone.now().timestamp()
    session.save()
