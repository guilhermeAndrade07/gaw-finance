"""MFA obrigatório para todo usuário, com validade de 48h."""
from datetime import timedelta

import pyotp
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import MFASetup
from accounts.testing import login_with_mfa


class MFARequiredForEveryoneTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='comum', email='comum@gawfinance.com', password='senha-123')

    def _confirm_setup(self):
        MFASetup.objects.create(user=self.user, secret=pyotp.random_base32(), confirmed_at=timezone.now())

    def _verified_hours_ago(self, hours):
        session = self.client.session
        session['mfa_verified'] = True
        session['mfa_verified_user_id'] = self.user.pk
        session['mfa_verified_at'] = (timezone.now() - timedelta(hours=hours)).timestamp()
        session.save()

    def test_regular_user_without_mfa_must_set_it_up(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('mfa_setup')))

    def test_regular_user_with_mfa_must_verify_it(self):
        self._confirm_setup()
        self.client.force_login(self.user)

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('mfa_verify')))

    def test_regular_user_after_mfa_reaches_dashboard(self):
        login_with_mfa(self.client, self.user)

        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_verification_lasts_48_hours(self):
        self._confirm_setup()
        self.client.force_login(self.user)

        self._verified_hours_ago(47)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

        self._verified_hours_ago(49)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('mfa_verify')))

    def test_session_and_mfa_last_the_same_48_hours(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 48 * 60 * 60)
        self.assertEqual(settings.MFA_VERIFICATION_VALIDITY_HOURS, 48)

    def test_authorizing_an_ai_requires_mfa(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse('assistant_authorize'))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('mfa_setup')))
