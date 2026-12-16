from decimal import Decimal

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User


class AccountsAuthTests(APITestCase):
    def test_register_and_jwt_login_flow(self):
        reg_res = self.client.post(
            reverse('auth-register'),
            {
                'username': 'jwt_user',
                'email': 'jwt@example.com',
                'password': 'password123',
                'role': 'USER',
            },
            format='json',
        )
        self.assertEqual(reg_res.status_code, status.HTTP_201_CREATED)

        login_res = self.client.post(
            reverse('auth-login'),
            {'username': 'jwt_user', 'password': 'password123'},
            format='json',
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        access_token = login_res.data['access']

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access_token}')
        me_res = self.client.get(reverse('auth-me'))
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data['role'], User.Role.USER)

        wallet_res = self.client.get(reverse('wallet-detail'))
        self.assertEqual(wallet_res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(wallet_res.data['balance']), Decimal('0.00'))

    def test_standard_user_cannot_set_provider_rate(self):
        res = self.client.post(
            reverse('auth-register'),
            {
                'username': 'bad_user',
                'password': 'password123',
                'role': 'USER',
                'per_minute_rate': '50.00',
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
