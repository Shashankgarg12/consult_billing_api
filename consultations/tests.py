from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
from consultations.models import ConsultationSession, SessionBillingRecord
from wallet.models import Wallet


class ConsultationSessionAndBillingTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='patient',
            password='password123',
            role=User.Role.USER,
        )
        self.provider = User.objects.create_user(
            username='doctor',
            password='password123',
            role=User.Role.PROVIDER,
            per_minute_rate=Decimal('50.00'),
        )
        self.other_provider = User.objects.create_user(
            username='other_doctor',
            password='password123',
            role=User.Role.PROVIDER,
        )

    def _recharge_user(self, amount: str):
        self.client.force_authenticate(user=self.user)
        init_res = self.client.post(
            reverse('recharge-initiate'),
            {'amount': amount},
            format='json',
        )
        self.assertEqual(init_res.status_code, status.HTTP_201_CREATED)
        cb_res = self.client.post(
            reverse('recharge-callback'),
            {'reference': init_res.data['reference'], 'status': 'success'},
            format='json',
        )
        self.assertEqual(cb_res.status_code, status.HTTP_200_OK)

    def _create_accepted_session(self, per_minute_cost: str = '50.00') -> int:
        self.client.force_authenticate(user=self.user)
        create_res = self.client.post(
            reverse('session-list-create'),
            {'per_minute_cost': per_minute_cost},
            format='json',
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data['status'], ConsultationSession.Status.UNASSIGNED)
        session_id = create_res.data['id']

        assign_res = self.client.post(
            reverse('session-assign', args=[session_id]),
            {'provider_id': self.provider.id},
            format='json',
        )
        self.assertEqual(assign_res.status_code, status.HTTP_200_OK)
        self.assertEqual(assign_res.data['status'], ConsultationSession.Status.ASSIGNED)

        self.client.force_authenticate(user=self.provider)
        accept_res = self.client.post(reverse('session-accept', args=[session_id]))
        self.assertEqual(accept_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            accept_res.data['status'],
            ConsultationSession.Status.ACCEPTED_BY_PROVIDER,
        )
        return session_id

    def test_insufficient_balance_prevents_session_start(self):
        """Required Scenario 1: User with < 5x per-minute cost cannot start session."""
        self._recharge_user('200.00')  # Needs 5 * 50 = 250.00
        session_id = self._create_accepted_session('50.00')

        self.client.force_authenticate(user=self.user)
        start_res = self.client.post(reverse('session-start', args=[session_id]))
        self.assertEqual(start_res.status_code, status.HTTP_400_BAD_REQUEST)

        session = ConsultationSession.objects.get(pk=session_id)
        self.assertEqual(session.status, ConsultationSession.Status.ACCEPTED_BY_PROVIDER)

    def test_happy_path_recharge_to_end_with_two_minutes_billed(self):
        """Required Scenario 2: Recharge -> Create -> Assign -> Accept -> Start -> Bill 2m -> End."""
        self._recharge_user('300.00')
        session_id = self._create_accepted_session('50.00')

        t0 = timezone.now()
        with patch('django.utils.timezone.now', return_value=t0):
            self.client.force_authenticate(user=self.user)
            start_res = self.client.post(reverse('session-start', args=[session_id]))
            self.assertEqual(start_res.status_code, status.HTTP_200_OK)
            self.assertEqual(start_res.data['status'], ConsultationSession.Status.IN_PROGRESS)
            self.assertTrue(start_res.data['cost_locked'])

        # Advance 2 minutes and trigger synchronous billing
        with patch('django.utils.timezone.now', return_value=t0 + timedelta(minutes=2)):
            bill_res = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
            self.assertEqual(bill_res.status_code, status.HTTP_200_OK)
            self.assertEqual(bill_res.data['newly_billed_minutes'], 2)
            self.assertEqual(Decimal(bill_res.data['newly_billed_amount']), Decimal('100.00'))
            self.assertEqual(Decimal(bill_res.data['wallet_balance']), Decimal('200.00'))
            self.assertFalse(bill_res.data['auto_ended'])

            end_res = self.client.post(reverse('session-end', args=[session_id]))
            self.assertEqual(end_res.status_code, status.HTTP_200_OK)
            self.assertEqual(end_res.data['status'], ConsultationSession.Status.COMPLETED)
            self.assertEqual(end_res.data['ended_by'], ConsultationSession.EndedBy.USER)
            self.assertEqual(end_res.data['billed_minutes'], 2)
            self.assertEqual(Decimal(end_res.data['total_billed_amount']), Decimal('100.00'))
            self.assertEqual(end_res.data['actual_talk_seconds'], 120)

        wallet = Wallet.objects.get(user=self.user)
        self.assertEqual(wallet.balance, Decimal('200.00'))

    def test_balance_runs_out_auto_ends_session_with_non_negative_wallet(self):
        """Required Scenario 3: Balance runs out mid-session -> auto-ends, non-negative wallet, reason recorded."""
        # Start with ₹290 at ₹50/min (covers 5 minutes = ₹250, leaves ₹40 which cannot pay minute 6)
        self._recharge_user('290.00')
        session_id = self._create_accepted_session('50.00')

        t0 = timezone.now()
        with patch('django.utils.timezone.now', return_value=t0):
            self.client.force_authenticate(user=self.user)
            start_res = self.client.post(reverse('session-start', args=[session_id]))
            self.assertEqual(start_res.status_code, status.HTTP_200_OK)

        # Bill first 5 minutes
        with patch('django.utils.timezone.now', return_value=t0 + timedelta(minutes=5)):
            bill_5 = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
            self.assertEqual(bill_5.status_code, status.HTTP_200_OK)
            self.assertEqual(Decimal(bill_5.data['wallet_balance']), Decimal('40.00'))
            self.assertFalse(bill_5.data['auto_ended'])

        # Minute 6 arrives; ₹40 < ₹50 -> cannot pay next minute -> auto-end
        with patch('django.utils.timezone.now', return_value=t0 + timedelta(minutes=6, seconds=10)):
            bill_6 = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
            self.assertEqual(bill_6.status_code, status.HTTP_200_OK)
            self.assertTrue(bill_6.data['auto_ended'])
            self.assertEqual(bill_6.data['newly_billed_minutes'], 0)
            self.assertEqual(Decimal(bill_6.data['wallet_balance']), Decimal('40.00'))

            session_data = bill_6.data['session']
            self.assertEqual(session_data['status'], ConsultationSession.Status.COMPLETED)
            self.assertEqual(session_data['ended_by'], ConsultationSession.EndedBy.SYSTEM)
            self.assertEqual(session_data['end_reason'], 'Insufficient Balance')
            self.assertEqual(session_data['billed_minutes'], 5)
            self.assertEqual(session_data['actual_talk_seconds'], 370)

        wallet = Wallet.objects.get(user=self.user)
        self.assertEqual(wallet.balance, Decimal('40.00'))
        self.assertGreaterEqual(wallet.balance, Decimal('0.00'))

    def test_invalid_state_transitions_return_400(self):
        """Required Scenario 4: Invalid transitions return HTTP 400 with meaningful error."""
        self._recharge_user('500.00')
        self.client.force_authenticate(user=self.user)

        create_res = self.client.post(
            reverse('session-list-create'),
            {'per_minute_cost': '50.00'},
            format='json',
        )
        session_id = create_res.data['id']

        # Ending before starting (unassigned) -> 400
        end_before_start = self.client.post(reverse('session-end', args=[session_id]))
        self.assertEqual(end_before_start.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('detail', end_before_start.data)

        # Starting before assigned/accepted -> 400
        start_unassigned = self.client.post(reverse('session-start', args=[session_id]))
        self.assertEqual(start_unassigned.status_code, status.HTTP_400_BAD_REQUEST)

        # Billing before in_progress -> 400
        bill_unassigned = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
        self.assertEqual(bill_unassigned.status_code, status.HTTP_400_BAD_REQUEST)

        # Provider accepting unassigned session -> 400
        self.client.force_authenticate(user=self.provider)
        accept_unassigned = self.client.post(reverse('session-accept', args=[session_id]))
        self.assertEqual(accept_unassigned.status_code, status.HTTP_400_BAD_REQUEST)

    def test_duplicate_billing_for_same_minute_charges_only_once(self):
        """Required Scenario 6: Triggering billing twice for the same minute charges only once."""
        self._recharge_user('500.00')
        session_id = self._create_accepted_session('50.00')

        t0 = timezone.now()
        with patch('django.utils.timezone.now', return_value=t0):
            self.client.force_authenticate(user=self.user)
            self.client.post(reverse('session-start', args=[session_id]))

        with patch('django.utils.timezone.now', return_value=t0 + timedelta(minutes=2)):
            first_bill = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
            self.assertEqual(first_bill.status_code, status.HTTP_200_OK)
            self.assertEqual(first_bill.data['newly_billed_minutes'], 2)
            self.assertEqual(Decimal(first_bill.data['wallet_balance']), Decimal('400.00'))

            # Duplicate trigger at the same billable minute
            second_bill = self.client.post(reverse('session-bill', args=[session_id]), {}, format='json')
            self.assertEqual(second_bill.status_code, status.HTTP_200_OK)
            self.assertEqual(second_bill.data['newly_billed_minutes'], 0)
            self.assertEqual(Decimal(second_bill.data['newly_billed_amount']), Decimal('0.00'))
            self.assertEqual(Decimal(second_bill.data['wallet_balance']), Decimal('400.00'))

            # Also verify explicit elapsed_minutes=2 does not re-charge
            third_bill = self.client.post(
                reverse('session-bill', args=[session_id]),
                {'elapsed_minutes': 2},
                format='json',
            )
            self.assertEqual(third_bill.status_code, status.HTTP_200_OK)
            self.assertEqual(third_bill.data['newly_billed_minutes'], 0)
            self.assertEqual(Decimal(third_bill.data['wallet_balance']), Decimal('400.00'))

        self.assertEqual(
            SessionBillingRecord.objects.filter(session_id=session_id).count(),
            2,
        )

    def test_user_cannot_have_two_active_sessions_simultaneously(self):
        self._recharge_user('1000.00')
        s1 = self._create_accepted_session('50.00')
        s2 = self._create_accepted_session('50.00')

        self.client.force_authenticate(user=self.user)
        res1 = self.client.post(reverse('session-start', args=[s1]))
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        res2 = self.client.post(reverse('session-start', args=[s2]))
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('active session', res2.data['detail'].lower())

    def test_provider_can_end_active_session(self):
        self._recharge_user('500.00')
        session_id = self._create_accepted_session('50.00')

        self.client.force_authenticate(user=self.user)
        self.client.post(reverse('session-start', args=[session_id]))

        self.client.force_authenticate(user=self.provider)
        end_res = self.client.post(reverse('session-end', args=[session_id]))
        self.assertEqual(end_res.status_code, status.HTTP_200_OK)
        self.assertEqual(end_res.data['status'], ConsultationSession.Status.COMPLETED)
        self.assertEqual(end_res.data['ended_by'], ConsultationSession.EndedBy.PROVIDER)

    def test_per_minute_cost_cannot_be_changed_once_started(self):
        self._recharge_user('500.00')
        session_id = self._create_accepted_session('50.00')

        self.client.force_authenticate(user=self.user)
        self.client.post(reverse('session-start', args=[session_id]))

        session = ConsultationSession.objects.get(pk=session_id)
        session.per_minute_cost = Decimal('100.00')
        with self.assertRaises(ValidationError):
            session.save()

    def test_role_and_ownership_permissions_enforced(self):
        self._recharge_user('500.00')
        self.client.force_authenticate(user=self.user)
        create_res = self.client.post(
            reverse('session-list-create'),
            {'per_minute_cost': '50.00', 'provider_id': self.provider.id},
            format='json',
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        session_id = create_res.data['id']

        # Unassigned provider cannot accept
        self.client.force_authenticate(user=self.other_provider)
        wrong_accept = self.client.post(reverse('session-accept', args=[session_id]))
        self.assertEqual(wrong_accept.status_code, status.HTTP_403_FORBIDDEN)

        # User cannot accept as provider
        self.client.force_authenticate(user=self.user)
        user_accept = self.client.post(reverse('session-accept', args=[session_id]))
        self.assertEqual(user_accept.status_code, status.HTTP_403_FORBIDDEN)

        # Assigned provider accepts, then cancels before start
        self.client.force_authenticate(user=self.provider)
        self.assertEqual(
            self.client.post(reverse('session-accept', args=[session_id])).status_code,
            status.HTTP_200_OK,
        )
        cancel_res = self.client.post(reverse('session-cancel', args=[session_id]))
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_res.data['status'], ConsultationSession.Status.CANCELLED)
