from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from wallet.models import RechargeTransaction, Wallet, WalletTransaction


class WalletServiceError(Exception):
    """Base domain error for wallet operations."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class InsufficientWalletBalanceError(WalletServiceError):
    """Raised when a wallet cannot cover a requested debit."""


@dataclass
class RechargeCallbackResult:
    recharge: RechargeTransaction
    wallet: Wallet
    already_processed: bool


def initiate_recharge(*, user, amount: Decimal, reference: str | None = None) -> RechargeTransaction:
    """Create a pending mock recharge transaction for the given user."""
    if amount <= Decimal('0.00'):
        raise WalletServiceError('Recharge amount must be greater than 0.')

    kwargs = {'user': user, 'amount': amount}
    if reference:
        if RechargeTransaction.objects.filter(reference=reference).exists():
            raise WalletServiceError('Recharge reference already exists.')
        kwargs['reference'] = reference

    return RechargeTransaction.objects.create(**kwargs)


@transaction.atomic
def process_recharge_callback(*, reference: str, status: str) -> RechargeCallbackResult:
    """
    Process a mock recharge callback idempotently.

    Duplicate successful callbacks for the same reference credit the wallet at most once.
    """
    if status not in (RechargeTransaction.Status.SUCCESS, RechargeTransaction.Status.FAILED):
        raise WalletServiceError("Callback status must be 'success' or 'failed'.")

    try:
        recharge = RechargeTransaction.objects.select_for_update().get(reference=reference)
    except RechargeTransaction.DoesNotExist as exc:
        raise WalletServiceError(
            f"Recharge transaction '{reference}' not found.",
            status_code=404,
        ) from exc

    wallet = Wallet.objects.select_for_update().get(user=recharge.user)

    if recharge.status != RechargeTransaction.Status.PENDING:
        if recharge.status == status:
            return RechargeCallbackResult(
                recharge=recharge,
                wallet=wallet,
                already_processed=True,
            )
        raise WalletServiceError(
            f"Recharge '{reference}' is already finalized as '{recharge.status}'."
        )

    now = timezone.now()
    if status == RechargeTransaction.Status.SUCCESS:
        wallet.balance += recharge.amount
        wallet.save(update_fields=['balance', 'updated_at'])

        WalletTransaction.objects.create(
            wallet=wallet,
            transaction_type=WalletTransaction.Type.CREDIT,
            amount=recharge.amount,
            balance_after=wallet.balance,
            idempotency_key=f'recharge:{recharge.reference}',
            description=f'Wallet recharge ({recharge.reference})',
        )

    recharge.status = status
    recharge.completed_at = now
    recharge.save(update_fields=['status', 'completed_at', 'updated_at'])

    return RechargeCallbackResult(
        recharge=recharge,
        wallet=wallet,
        already_processed=False,
    )


@transaction.atomic
def debit_wallet(
    *,
    user,
    amount: Decimal,
    idempotency_key: str,
    description: str = '',
) -> tuple[Wallet, bool]:
    """
    Atomically debit `amount` from `user`'s wallet using an idempotency key.

    Returns (wallet, charged) where `charged` is False if the same idempotency_key
    was already applied. Raises InsufficientWalletBalanceError if balance < amount.
    """
    if amount <= Decimal('0.00'):
        raise WalletServiceError('Debit amount must be greater than 0.')

    wallet = Wallet.objects.select_for_update().get(user=user)

    if WalletTransaction.objects.filter(idempotency_key=idempotency_key).exists():
        return wallet, False

    if wallet.balance < amount:
        raise InsufficientWalletBalanceError(
            f'Insufficient wallet balance: available {wallet.balance}, required {amount}.'
        )

    wallet.balance -= amount
    wallet.save(update_fields=['balance', 'updated_at'])

    try:
        WalletTransaction.objects.create(
            wallet=wallet,
            transaction_type=WalletTransaction.Type.DEBIT,
            amount=amount,
            balance_after=wallet.balance,
            idempotency_key=idempotency_key,
            description=description,
        )
    except IntegrityError:
        # Concurrent duplicate request caught by unique idempotency_key constraint.
        wallet.refresh_from_db()
        return wallet, False

    return wallet, True
