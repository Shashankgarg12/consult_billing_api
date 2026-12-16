from decimal import Decimal

from django.db import IntegrityError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
from wallet.models import RechargeTransaction, Wallet, WalletTransaction


class WalletAndRechargeTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='alice',
            password='password123',
            role=User.Role.USER,
        )
        self.provider = User.objects.create_user(
            username='dr_bob',
            password='password123',
            role=User.Role.PROVIDER,
        )

    def _auth_as(self, user):
        self.client.force_authenticate(user=user)

    def test_wallet_created_automatically_with_zero_balance(self):
        self._auth_as(self.user)
        response = self.client.get(reverse('wallet-detail'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(response.data['balance']), Decimal('0.00'))

    def test_wallet_balance_cannot_be_negative_at_db_level(self):
        wallet = Wallet.objects.get(user=self.user)
        wallet.balance = Decimal('-1.00')
        with self.assertRaises(IntegrityError):
            wallet.save()

    def test_duplicate_recharge_callback_credits_wallet_only_once(self):
        """Required Scenario 5: Duplicate successful recharge callback credits only once."""
        self._auth_as(self.user)
        init_res = self.client.post(
            reverse('recharge-initiate'),
            {'amount': '500.00'},
            format='json',
        )
        self.assertEqual(init_res.status_code, status.HTTP_201_CREATED)
        reference = init_res.data['reference']
        self.assertEqual(init_res.data['status'], RechargeTransaction.Status.PENDING)

        # First successful callback credits the wallet
        cb1 = self.client.post(
            reverse('recharge-callback'),
            {'reference': reference, 'status': 'success'},
            format='json',
        )
        self.assertEqual(cb1.status_code, status.HTTP_200_OK)
        self.assertFalse(cb1.data['already_processed'])
        self.assertEqual(Decimal(cb1.data['wallet_balance']), Decimal('500.00'))

        # Second identical callback is idempotent and does NOT credit again
        cb2 = self.client.post(
            reverse('recharge-callback'),
            {'reference': reference, 'status': 'success'},
            format='json',
        )
        self.assertEqual(cb2.status_code, status.HTTP_200_OK)
        self.assertTrue(cb2.data['already_processed'])
        self.assertEqual(Decimal(cb2.data['wallet_balance']), Decimal('500.00'))

        wallet = Wallet.objects.get(user=self.user)
        self.assertEqual(wallet.balance, Decimal('500.00'))
        self.assertEqual(WalletTransaction.objects.filter(wallet=wallet).count(), 1)

    def test_failed_recharge_callback_does_not_credit_wallet_and_blocks_success(self):
        self._auth_as(self.user)
        init_res = self.client.post(
            reverse('recharge-initiate'),
            {'amount': '200.00'},
            format='json',
        )
        reference = init_res.data['reference']

        cb_fail = self.client.post(
            reverse('recharge-callback'),
            {'reference': reference, 'status': 'failed'},
            format='json',
        )
        self.assertEqual(cb_fail.status_code, status.HTTP_200_OK)
        self.assertEqual(cb_fail.data['recharge']['status'], 'failed')
        self.assertEqual(Decimal(cb_fail.data['wallet_balance']), Decimal('0.00'))

        cb_retry_success = self.client.post(
            reverse('recharge-callback'),
            {'reference': reference, 'status': 'success'},
            format='json',
        )
        self.assertEqual(cb_retry_success.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Wallet.objects.get(user=self.user).balance, Decimal('0.00'))

    def test_provider_cannot_initiate_user_recharge(self):
        self._auth_as(self.provider)
        res = self.client.post(
            reverse('recharge-initiate'),
            {'amount': '100.00'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
