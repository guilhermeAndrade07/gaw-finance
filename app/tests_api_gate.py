from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken


class ApiV1GateTests(TestCase):
    def setUp(self):
        caches['default'].clear()
        self.user = User.objects.create_user(username='gate-user', password='senha-forte-123')
        self.client = APIClient()

    def _login(self):
        return self.client.post(
            reverse('token_obtain_pair'),
            {'username': 'gate-user', 'password': 'senha-forte-123'},
            format='json',
        )

    @override_settings(API_V1_ENABLED=False)
    def test_token_login_is_gone_when_disabled(self):
        response = self._login()

        self.assertEqual(response.status_code, 404)
        self.assertNotIn('access', response.json())

    @override_settings(API_V1_ENABLED=False)
    def test_existing_token_cannot_read_data_when_disabled(self):
        access = str(RefreshToken.for_user(self.user).access_token)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')

        for name in ('bank-create-list-api-view', 'inflow-create-list-api-view', 'outflow-create-list-api-view'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 404)

    @override_settings(API_V1_ENABLED=False)
    def test_other_routes_keep_working_when_disabled(self):
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)
        self.assertEqual(self.client.get('/.well-known/oauth-authorization-server').status_code, 200)

    @override_settings(API_V1_ENABLED=True)
    def test_api_works_when_enabled(self):
        self.assertEqual(self._login().status_code, 200)
