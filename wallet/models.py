import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


def generate_recharge_reference() -> str:
    return f'RCH-{uuid.uuid4().hex[:16].upper()}'


class Wallet(models.Model):
    """Prepaid wallet belonging to a user; balance can never become negative."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='wallet',
    )
    balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(balance__gte=Decimal('0.00')),
                name='wallet_balance_non_negative',
            ),
        ]

    def __str__(self) -> str:
        return f'Wallet({self.user.username}: {self.balance})'


class RechargeTransaction(models.Model):
    """Tracks mock wallet recharge attempts and their callback status."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SUCCESS = 'success', 'Success'
        FAILED = 'failed', 'Failed'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='recharge_transactions',
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    reference = models.CharField(
        max_length=100,
        unique=True,
        default=generate_recharge_reference,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal('0.00')),
                name='recharge_amount_positive',
            ),
        ]
        ordering = ('-created_at',)

    def __str__(self) -> str:
        return f'Recharge({self.reference}: {self.amount} [{self.status}])'


class WalletTransaction(models.Model):
    """Immutable audit ledger of wallet credits and debits."""

    class Type(models.TextChoices):
        CREDIT = 'credit', 'Credit'
        DEBIT = 'debit', 'Debit'

    wallet = models.ForeignKey(
        Wallet,
        on_delete=models.CASCADE,
        related_name='transactions',
    )
    transaction_type = models.CharField(max_length=16, choices=Type.choices)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    balance_after = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    idempotency_key = models.CharField(max_length=150, unique=True)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal('0.00')),
                name='wallet_txn_amount_positive',
            ),
            models.CheckConstraint(
                condition=Q(balance_after__gte=Decimal('0.00')),
                name='wallet_txn_balance_after_non_negative',
            ),
        ]
        ordering = ('-created_at', '-id')

    def __str__(self) -> str:
        return f'{self.transaction_type.upper()} {self.amount} ({self.idempotency_key})'
