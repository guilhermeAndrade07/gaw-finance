from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Invite, MFASetup, RecoveryCode
from accounts.testing import login_with_mfa
from auditing import actions
from auditing.models import AuditEvent

PASSWORD = 'Senha-Forte-123!'


@override_settings(GAW_PUBLIC_URL='https://finance.exemplo.com')
class UserAdminTests(TestCase):
    def setUp(self):
        for cache in caches.all():
            cache.clear()
        self.admin = User.objects.create_superuser('chefe', 'chefe@exemplo.com', PASSWORD)
        self.common = User.objects.create_user('ana', 'ana@exemplo.com', PASSWORD)
        login_with_mfa(self.client, self.admin)

    def create_invite(self, **data):
        data = {'email': 'nova@exemplo.com', 'days': '7', **data}
        return self.client.post(reverse('invite_create'), data, follow=True)

    def test_only_superusers_have_access(self):
        invite = Invite.objects.create(
            email='x@exemplo.com', token_hash='x', expires_at=timezone.now() + timedelta(days=1),
        )
        requests = [
            ('get', reverse('user_list')),
            ('get', reverse('invite_create')),
            ('post', reverse('invite_create')),
            ('post', reverse('invite_cancel', args=[invite.pk])),
            ('post', reverse('user_reset_mfa', args=[self.admin.pk])),
        ]
        staff = User.objects.create_user('equipe', 'equipe@exemplo.com', PASSWORD, is_staff=True)
        for user in (self.common, staff):
            client = Client()
            login_with_mfa(client, user)
            for method, url in requests:
                with self.subTest(user=user.username, method=method, url=url):
                    self.assertEqual(getattr(client, method)(url).status_code, 403)
        for method, url in requests:
            with self.subTest(user='anônimo', url=url):
                response = getattr(Client(), method)(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse('login'), response['Location'])
        self.assertEqual(Invite.objects.get().status, 'pending')
        self.assertTrue(MFASetup.objects.filter(user=self.admin).exists())

    def test_menu_item_only_for_superusers(self):
        url = f'href="{reverse("user_list")}"'
        self.assertContains(self.client.get(reverse('account_list')), url)
        client = Client()
        login_with_mfa(client, self.common)
        self.assertNotContains(client.get(reverse('account_list')), url)

    def test_list_shows_users_without_mfa_and_filters(self):
        response = self.client.get(reverse('user_list'))
        self.assertContains(response, 'ana@exemplo.com')
        self.assertContains(response, 'Não configurado')
        response = self.client.get(reverse('user_list'), {'q': 'ANA@'})
        self.assertEqual(list(response.context['users']), [self.common])

    def test_link_is_shown_once_and_only_hash_is_stored(self):
        response = self.create_invite()
        url = response.context['new_invite']['url']
        self.assertTrue(url.startswith('https://finance.exemplo.com/invite/'))
        self.assertContains(response, url)
        self.assertIn('no-store', response['Cache-Control'])
        invite = Invite.objects.get()
        self.assertEqual(invite.token_hash, Invite.hash_token(url.rstrip('/').split('/')[-1]))
        self.assertEqual(invite.created_by, self.admin)
        self.assertNotContains(self.client.get(reverse('user_list')), url)
        event = AuditEvent.objects.get(action=actions.INVITE_CREATE)
        self.assertNotIn(url.rstrip('/').split('/')[-1], str(event.metadata))

    def accept(self, invite_response, name):
        path = invite_response.context['new_invite']['url'].removeprefix('https://finance.exemplo.com')
        return Client().post(path, {'name': name, 'password': PASSWORD, 'confirm_password': PASSWORD})

    def test_invite_is_common_by_default_and_admin_when_chosen(self):
        self.assertRedirects(
            self.accept(self.create_invite(), 'nova'), reverse('mfa_setup'), fetch_redirect_response=False,
        )
        user = User.objects.get(username='nova')
        self.assertEqual(user.email, 'nova@exemplo.com')
        self.assertFalse(user.is_superuser or user.is_staff)

        self.accept(self.create_invite(email='socio@exemplo.com', is_superuser='on'), 'socio')
        user = User.objects.get(username='socio')
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertEqual(AuditEvent.objects.filter(action=actions.INVITE_ACCEPT).count(), 2)

    def test_existing_email_and_bad_validity_are_refused(self):
        self.assertContains(self.create_invite(email='ANA@exemplo.com'), 'Já existe uma conta com este e-mail.')
        self.create_invite(days='365')
        self.assertFalse(Invite.objects.exists())

    def test_new_invite_cancels_previous_for_same_email(self):
        first = self.create_invite()
        second = self.create_invite(email='NOVA@exemplo.com')
        self.assertEqual(self.accept(first, 'nova').status_code, 410)
        self.assertEqual(self.accept(second, 'nova').status_code, 302)

    def test_cancelled_invite_stops_working(self):
        response = self.create_invite()
        url = reverse('invite_cancel', args=[Invite.objects.get().pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertEqual(Invite.objects.get().status, 'cancelled')
        self.assertEqual(self.accept(response, 'nova').status_code, 410)
        self.assertFalse(User.objects.filter(email='nova@exemplo.com').exists())
        self.client.post(url)
        self.assertEqual(AuditEvent.objects.filter(action=actions.INVITE_CANCEL).count(), 1)

    def test_invite_is_refused_when_email_got_an_account(self):
        response = self.create_invite()
        User.objects.create_user('outra', 'nova@exemplo.com', PASSWORD)
        self.assertEqual(self.accept(response, 'nova').status_code, 410)

    def test_reset_mfa_ends_sessions_and_requires_new_setup(self):
        client = Client()
        login_with_mfa(client, self.common)
        RecoveryCode.objects.create(user=self.common, code_hash='abc')
        url = reverse('user_reset_mfa', args=[self.common.pk])
        self.assertEqual(self.client.get(url).status_code, 405)

        self.assertContains(self.client.post(url, follow=True), 'MFA de ana resetado')

        self.assertFalse(MFASetup.objects.filter(user=self.common).exists())
        self.assertFalse(RecoveryCode.objects.filter(user=self.common).exists())
        self.assertIn(reverse('login'), client.get(reverse('account_list'))['Location'])
        client.force_login(self.common)
        self.assertIn(reverse('mfa_setup'), client.get(reverse('account_list'))['Location'])
        # Quem resetou continua conectado.
        self.assertEqual(self.client.get(reverse('user_list')).status_code, 200)
        event = AuditEvent.objects.get(action=actions.MFA_RESET)
        self.assertEqual((event.actor, event.resource_id), (self.admin, str(self.common.pk)))

    def test_cannot_reset_own_mfa(self):
        self.client.post(reverse('user_reset_mfa', args=[self.admin.pk]))
        self.assertTrue(MFASetup.objects.filter(user=self.admin, confirmed_at__isnull=False).exists())

    def test_posts_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        login_with_mfa(client, self.admin)
        response = client.post(reverse('user_reset_mfa', args=[self.common.pk]))
        self.assertEqual(response.status_code, 403)
