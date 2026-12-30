from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from inventory.models import Shop

User = get_user_model()


class AuthAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.password = 'KiranaSafe#2026'
        self.user = User.objects.create_user(
            username='ramesh',
            email='ramesh@example.com',
            first_name='Ramesh',
            password=self.password,
        )
        self.shop = Shop.objects.create(owner=self.user, name='Ramesh Kirana')

    def login(self, username='ramesh', password=None):
        return self.client.post(
            '/api/auth/login/',
            {'username': username, 'password': self.password if password is None else password},
            format='json',
        )

    def test_register_creates_user_and_shop(self):
        response = self.client.post(
            '/api/auth/register/',
            {
                'username': 'suresh',
                'password': 'StrongPassword#99',
                'email': 'suresh@example.com',
                'first_name': 'Suresh',
                'shop_name': '  Suresh Mart  ',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn('password', response.data)
        self.assertEqual(response.data['username'], 'suresh')
        self.assertEqual(response.data['shop']['name'], 'Suresh Mart')

        user = User.objects.get(username='suresh')
        self.assertTrue(user.check_password('StrongPassword#99'))
        self.assertEqual(user.shop.name, 'Suresh Mart')

    def test_register_without_shop_name(self):
        response = self.client.post(
            '/api/auth/register/',
            {'username': 'meena', 'password': 'StrongPassword#99'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(response.data['shop'])
        self.assertFalse(Shop.objects.filter(owner__username='meena').exists())

    def test_register_rejects_weak_password_and_duplicate_username(self):
        weak = self.client.post(
            '/api/auth/register/',
            {'username': 'newuser', 'password': '123'},
            format='json',
        )
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', weak.data)

        duplicate = self.client.post(
            '/api/auth/register/',
            {'username': 'ramesh', 'password': 'StrongPassword#99'},
            format='json',
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('username', duplicate.data)

    def test_login_issues_access_and_refresh_tokens_with_expected_lifetimes(self):
        response = self.login()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        access = AccessToken(response.data['access'])
        refresh = RefreshToken(response.data['refresh'])
        self.assertEqual(access['exp'] - access['iat'], int(timedelta(minutes=15).total_seconds()))
        self.assertEqual(refresh['exp'] - refresh['iat'], int(timedelta(days=7).total_seconds()))

    def test_login_rejects_invalid_credentials(self):
        response = self.login(password='wrong-password')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_is_rate_limited(self):
        statuses = [self.login(password='wrong-password').status_code for _ in range(11)]
        self.assertEqual(statuses[:10], [status.HTTP_401_UNAUTHORIZED] * 10)
        self.assertEqual(statuses[10], status.HTTP_429_TOO_MANY_REQUESTS)

    def test_refresh_rotates_and_blacklists_previous_token(self):
        tokens = self.login().data
        refreshed = self.client.post(
            '/api/auth/refresh/',
            {'refresh': tokens['refresh']},
            format='json',
        )
        self.assertEqual(refreshed.status_code, status.HTTP_200_OK)
        self.assertIn('access', refreshed.data)
        self.assertIn('refresh', refreshed.data)
        self.assertNotEqual(refreshed.data['refresh'], tokens['refresh'])

        reused = self.client.post(
            '/api/auth/refresh/',
            {'refresh': tokens['refresh']},
            format='json',
        )
        self.assertEqual(reused.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_refresh_ignores_expired_authorization_header(self):
        tokens = self.login().data
        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {expired}')

        refreshed = self.client.post(
            '/api/auth/refresh/',
            {'refresh': tokens['refresh']},
            format='json',
        )
        self.assertEqual(refreshed.status_code, status.HTTP_200_OK)

    def test_profile_requires_valid_token_and_returns_user_and_shop(self):
        anonymous = self.client.get('/api/auth/profile/')
        self.assertEqual(anonymous.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.credentials(HTTP_AUTHORIZATION='Bearer invalid.token.value')
        invalid = self.client.get('/api/auth/profile/')
        self.assertEqual(invalid.status_code, status.HTTP_401_UNAUTHORIZED)

        expired = AccessToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {expired}')
        expired_response = self.client.get('/api/auth/profile/')
        self.assertEqual(expired_response.status_code, status.HTTP_401_UNAUTHORIZED)

        access = self.login().data['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        profile = self.client.get('/api/auth/profile/')
        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(
            profile.data,
            {
                'id': self.user.id,
                'username': 'ramesh',
                'email': 'ramesh@example.com',
                'first_name': 'Ramesh',
                'last_name': '',
                'shop': {'id': self.shop.id, 'name': 'Ramesh Kirana'},
            },
        )

    def test_logout_blacklists_refresh_token(self):
        unauthenticated = self.client.post('/api/auth/logout/', {'refresh': 'x'}, format='json')
        self.assertEqual(unauthenticated.status_code, status.HTTP_401_UNAUTHORIZED)

        tokens = self.login().data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        logout = self.client.post(
            '/api/auth/logout/', {'refresh': tokens['refresh']}, format='json'
        )
        self.assertEqual(logout.status_code, status.HTTP_204_NO_CONTENT)

        duplicate = self.client.post(
            '/api/auth/logout/', {'refresh': tokens['refresh']}, format='json'
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)

        refreshed = self.client.post(
            '/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json'
        )
        self.assertEqual(refreshed.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_rejects_another_users_refresh_token(self):
        other_user = User.objects.create_user(username='other', password=self.password)
        other_refresh = str(RefreshToken.for_user(other_user))
        my_access = self.login().data['access']

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {my_access}')
        response = self.client.post(
            '/api/auth/logout/', {'refresh': other_refresh}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        still_valid = self.client.post(
            '/api/auth/refresh/', {'refresh': other_refresh}, format='json'
        )
        self.assertEqual(still_valid.status_code, status.HTTP_200_OK)
