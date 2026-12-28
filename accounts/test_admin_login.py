"""Login do admin pela tela do sistema e atalho "Painel administrativo"."""
import pyotp
from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import MFASetup
from accounts.testing import login_with_mfa


class AdminLoginRedirectTests(TestCase):
    def setUp(self):
        caches['default'].clear()
        self.staff = User.objects.create_user(
            username='chefe', email='chefe@gawfinance.com', password='senha-forte-123', is_staff=True,
            is_superuser=True,
        )
        self.regular = User.objects.create_user(
            username='comum', email='comum@gawfinance.com', password='senha-forte-123',
        )

    def verify_mfa(self, user):
        MFASetup.objects.create(user=user, secret=pyotp.random_base32(), confirmed_at=timezone.now())
        session = self.client.session
        session['mfa_verified'] = True
        session['mfa_verified_user_id'] = user.pk
        session['mfa_verified_at'] = timezone.now().timestamp()
        session.save()

    def test_admin_login_page_redirects_to_system_login(self):
        response = self.client.get('/admin/login/?next=/admin/auth/user/')
        self.assertRedirects(response, f"{reverse('login')}?next=%2Fadmin%2Fauth%2Fuser%2F",
                             fetch_redirect_response=False)

    def test_admin_index_ends_on_system_login(self):
        response = self.client.get('/admin/', follow=True)
        self.assertEqual(response.redirect_chain[-1][0], f"{reverse('login')}?next=%2Fadmin%2F")
        self.assertContains(response, 'GAW Finance')
        self.assertNotContains(response, 'Site de administração do Django')

    def test_external_next_is_ignored(self):
        response = self.client.get('/admin/login/?next=https://malicioso.exemplo/')
        self.assertRedirects(response, f"{reverse('login')}?next=%2Fadmin%2F", fetch_redirect_response=False)

    def test_admin_login_post_does_not_authenticate(self):
        response = self.client.post('/admin/login/', {'username': 'chefe', 'password': 'senha-forte-123'})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_staff_login_goes_back_to_admin_after_mfa(self):
        response = self.client.post(
            f"{reverse('login')}?next=/admin/",
            {'email': 'chefe@gawfinance.com', 'password': 'senha-forte-123'},
        )
        self.assertRedirects(response, '/admin/', fetch_redirect_response=False)
        # Sem MFA verificado, o middleware manda para o MFA guardando o destino.
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/mfa/', response['Location'])
        self.assertIn('next=%2Fadmin%2F', response['Location'])

        self.verify_mfa(self.staff)
        self.assertEqual(self.client.get('/admin/').status_code, 200)

    def test_celery_panel_also_uses_system_login(self):
        response = self.client.get('/dj-celery-panel/', follow=True)
        self.assertTrue(response.redirect_chain[-1][0].startswith(reverse('login')))

    def test_profile_menu_shows_admin_link_only_for_staff(self):
        self.client.force_login(self.staff)
        self.verify_mfa(self.staff)
        self.assertContains(self.client.get(reverse('dashboard')), 'Painel administrativo')

        login_with_mfa(self.client, self.regular)
        self.assertNotContains(self.client.get(reverse('dashboard')), 'Painel administrativo')
