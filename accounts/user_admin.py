"""Tela "Usuários" (só superusuários): lista, convites e reset do MFA.

Não mostra nenhum dado financeiro. O convite é um link de uso único: quem recebe
escolhe a própria senha, e o administrador nunca a conhece.
"""
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from auditing import actions
from auditing.services import record_audit_event
from authentication.services import blacklist_user_tokens

from .forms import InviteCreateForm
from .models import Invite, MFASetup, RecoveryCode

INVITE_LINK_SESSION_KEY = 'new_invite_link'
RECENT_INVITES = 20


def superuser_required(view):
    @wraps(view)
    @never_cache
    @login_required(login_url='login')
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


@superuser_required
def user_list(request):
    search = request.GET.get('q', '').strip()
    users = User.objects.select_related('mfa_setup').order_by('username')
    if search:
        users = users.filter(Q(username__icontains=search) | Q(email__icontains=search))
    return render(request, 'accounts/user_list.html', {
        'users': users,
        'search': search,
        'invites': Invite.objects.select_related('created_by')[:RECENT_INVITES],
        # O link só existe nesta resposta: no banco fica apenas o hash.
        'new_invite': request.session.pop(INVITE_LINK_SESSION_KEY, None),
    })


@superuser_required
def invite_create(request):
    form = InviteCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        email = form.cleaned_data['email']
        now = timezone.now()
        token = Invite.generate_token()
        with transaction.atomic():
            # Um convite válido por e-mail: gerar outro cancela o anterior.
            Invite.objects.pending().filter(email__iexact=email).update(cancelled_at=now)
            invite = Invite.objects.create(
                email=email,
                token_hash=Invite.hash_token(token),
                is_superuser=form.cleaned_data['is_superuser'],
                created_by=request.user,
                expires_at=now + timedelta(days=form.cleaned_data['days']),
            )
        record_audit_event(
            action=actions.INVITE_CREATE,
            user=request.user,
            resource_type='Invite',
            resource_id=invite.pk,
            description='Convite de usuário criado.',
            metadata={'email': email, 'is_superuser': invite.is_superuser},
            request=request,
        )
        request.session[INVITE_LINK_SESSION_KEY] = {
            'email': email,
            'url': settings.GAW_PUBLIC_URL + reverse('invite_accept', args=[token]),
            'is_superuser': invite.is_superuser,
            'expires_at': timezone.localtime(invite.expires_at).strftime('%d/%m/%Y às %H:%M'),
        }
        return redirect('user_list')
    return render(request, 'accounts/invite_create.html', {'form': form})


@superuser_required
@require_POST
def invite_cancel(request, pk):
    invite = get_object_or_404(Invite, pk=pk)
    if Invite.objects.pending().filter(pk=pk).update(cancelled_at=timezone.now()):
        record_audit_event(
            action=actions.INVITE_CANCEL,
            user=request.user,
            resource_type='Invite',
            resource_id=invite.pk,
            description='Convite de usuário cancelado.',
            metadata={'email': invite.email},
            request=request,
        )
        messages.success(request, f'Convite de {invite.email} cancelado. O link não funciona mais.')
    else:
        messages.error(request, 'Este convite já foi usado, cancelado ou venceu.')
    return redirect('user_list')


def end_user_sessions(user):
    """Encerra todas as sessões abertas do usuário."""
    keys = [
        session.session_key
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
        if session.get_decoded().get(SESSION_KEY) == str(user.pk)
    ]
    Session.objects.filter(session_key__in=keys).delete()


@superuser_required
@require_POST
def user_reset_mfa(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target == request.user:
        messages.error(request, 'Peça a outro administrador para resetar o seu próprio MFA.')
        return redirect('user_list')

    with transaction.atomic():
        MFASetup.objects.filter(user=target).delete()
        RecoveryCode.objects.filter(user=target).delete()
        # Sem isto, uma sessão aberta no aparelho perdido poderia configurar o MFA novo.
        end_user_sessions(target)
        blacklist_user_tokens(target)
        record_audit_event(
            action=actions.MFA_RESET,
            user=request.user,
            resource_type='User',
            resource_id=target.pk,
            description='MFA resetado por um administrador.',
            metadata={'username': target.username},
            request=request,
        )
    messages.success(
        request,
        f'MFA de {target.username} resetado. No próximo acesso, a pessoa entra com a senha e configura de novo.',
    )
    return redirect('user_list')
