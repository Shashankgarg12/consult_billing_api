from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from consultations.models import ConsultationSession, SessionBillingRecord
from wallet.models import Wallet
from wallet.services import InsufficientWalletBalanceError, debit_wallet


class SessionServiceError(Exception):
    """Base domain error for consultation session operations."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class InvalidStateTransitionError(SessionServiceError):
    """Raised when a requested state transition is not permitted."""


class SessionPermissionError(SessionServiceError):
    """Raised when an actor lacks permission for a session action."""

    def __init__(self, message: str):
        super().__init__(message, status_code=403)


class SessionNotFoundError(SessionServiceError):
    """Raised when a session does not exist."""

    def __init__(self, session_id: int):
        super().__init__(f'Consultation session {session_id} not found.', status_code=404)


@dataclass
class BillingResult:
    session: ConsultationSession
    wallet_balance: Decimal
    newly_billed_minutes: int
    newly_billed_amount: Decimal
    auto_ended: bool


def _get_locked_session(session_id: int) -> ConsultationSession:
    try:
        return ConsultationSession.objects.select_for_update().get(pk=session_id)
    except ConsultationSession.DoesNotExist as exc:
        raise SessionNotFoundError(session_id) from exc


@transaction.atomic
def create_session(
    *,
    user: User,
    per_minute_cost: Decimal | None = None,
    provider_id: int | None = None,
) -> ConsultationSession:
    """Create a new consultation session (unassigned, or assigned if provider_id is given)."""
    if user.role != User.Role.USER:
        raise SessionPermissionError('Only USER accounts can create consultation sessions.')

    provider = None
    if provider_id is not None:
        provider = User.objects.filter(pk=provider_id, role=User.Role.PROVIDER).first()
        if provider is None:
            raise SessionServiceError(f'Provider with id={provider_id} was not found.')

    if per_minute_cost is None:
        if provider and provider.per_minute_rate is not None:
            per_minute_cost = provider.per_minute_rate
        else:
            raise SessionServiceError('per_minute_cost is required.')

    if per_minute_cost <= Decimal('0.00'):
        raise SessionServiceError('per_minute_cost must be greater than 0.')

    session = ConsultationSession.objects.create(
        user=user,
        per_minute_cost=per_minute_cost,
        status=ConsultationSession.Status.UNASSIGNED,
    )

    if provider is not None:
        session = assign_session(session_id=session.id, actor=user, provider_id=provider.id)

    return session


@transaction.atomic
def assign_session(*, session_id: int, actor: User, provider_id: int) -> ConsultationSession:
    """Transition a session from unassigned -> assigned."""
    session = _get_locked_session(session_id)

    if session.status != ConsultationSession.Status.UNASSIGNED:
        raise InvalidStateTransitionError(
            f"Cannot assign session in '{session.status}' state. "
            "Session must be 'unassigned'."
        )

    if session.user_id != actor.id:
        raise SessionPermissionError('Only the session owner can assign a provider.')

    provider = User.objects.filter(pk=provider_id, role=User.Role.PROVIDER).first()
    if provider is None:
        raise SessionServiceError(f'Provider with id={provider_id} was not found.')

    session.provider = provider
    session.status = ConsultationSession.Status.ASSIGNED
    session.save(update_fields=['provider', 'status', 'updated_at'])
    return session


@transaction.atomic
def accept_session(*, session_id: int, provider: User) -> ConsultationSession:
    """Transition a session from assigned -> accepted_by_provider."""
    session = _get_locked_session(session_id)

    if provider.role != User.Role.PROVIDER:
        raise SessionPermissionError('Only PROVIDER accounts can accept a session.')

    if session.status != ConsultationSession.Status.ASSIGNED:
        raise InvalidStateTransitionError(
            f"Cannot accept session in '{session.status}' state. "
            "Session must be 'assigned'."
        )

    if session.provider_id != provider.id:
        raise SessionPermissionError('Only the assigned provider can accept this session.')

    session.status = ConsultationSession.Status.ACCEPTED_BY_PROVIDER
    session.save(update_fields=['status', 'updated_at'])
    return session


@transaction.atomic
def start_session(*, session_id: int, user: User) -> ConsultationSession:
    """
    Transition a session from accepted_by_provider -> in_progress.

    Enforces:
    - Only the session owner (USER) can start.
    - User cannot have another active (in_progress) session.
    - Wallet balance must be >= 5 x per_minute_cost.
    - Locks per_minute_cost once started.
    """
    session = _get_locked_session(session_id)

    if session.user_id != user.id:
        raise SessionPermissionError('Only the session owner can start this session.')

    if session.status != ConsultationSession.Status.ACCEPTED_BY_PROVIDER:
        raise InvalidStateTransitionError(
            f"Cannot start session in '{session.status}' state. "
            "Session must be 'accepted_by_provider'."
        )

    has_active = (
        ConsultationSession.objects.filter(
            user=user,
            status=ConsultationSession.Status.IN_PROGRESS,
        )
        .exclude(pk=session.pk)
        .exists()
    )
    if has_active:
        raise SessionServiceError(
            'User already has an active session in progress.',
            status_code=400,
        )

    wallet = Wallet.objects.select_for_update().get(user=user)
    multiplier = Decimal(settings.SESSION_MINIMUM_BALANCE_MULTIPLIER)
    minimum_required = session.per_minute_cost * multiplier

    if wallet.balance < minimum_required:
        raise SessionServiceError(
            f'Insufficient wallet balance to start session. '
            f'Minimum required is {minimum_required} ({multiplier}x per-minute cost), '
            f'available balance is {wallet.balance}.',
            status_code=400,
        )

    session.status = ConsultationSession.Status.IN_PROGRESS
    session.started_at = timezone.now()
    session.cost_locked = True
    session.save(update_fields=['status', 'started_at', 'cost_locked', 'updated_at'])
    return session


@transaction.atomic
def end_session(*, session_id: int, actor: User) -> ConsultationSession:
    """Transition an in_progress session -> completed by either user or provider."""
    session = _get_locked_session(session_id)

    if actor.id not in (session.user_id, session.provider_id):
        raise SessionPermissionError('You do not have permission to end this session.')

    if session.status != ConsultationSession.Status.IN_PROGRESS:
        raise InvalidStateTransitionError(
            f"Cannot end session in '{session.status}' state. "
            "Session must be 'in_progress'."
        )

    ended_by = (
        ConsultationSession.EndedBy.USER
        if actor.id == session.user_id
        else ConsultationSession.EndedBy.PROVIDER
    )
    now = timezone.now()
    elapsed_seconds = (
        max(0, int((now - session.started_at).total_seconds()))
        if session.started_at
        else 0
    )

    session.status = ConsultationSession.Status.COMPLETED
    session.ended_at = now
    session.ended_by = ended_by
    session.end_reason = f'Ended by {ended_by}'
    session.actual_talk_seconds = max(
        session.actual_talk_seconds,
        elapsed_seconds,
        session.billed_minutes * 60,
    )
    session.save(
        update_fields=[
            'status',
            'ended_at',
            'ended_by',
            'end_reason',
            'actual_talk_seconds',
            'updated_at',
        ]
    )
    return session


@transaction.atomic
def cancel_session(*, session_id: int, actor: User) -> ConsultationSession:
    """Cancel a session before it starts."""
    session = _get_locked_session(session_id)

    if actor.id not in (session.user_id, session.provider_id):
        raise SessionPermissionError('You do not have permission to cancel this session.')

    cancellable = (
        ConsultationSession.Status.UNASSIGNED,
        ConsultationSession.Status.ASSIGNED,
        ConsultationSession.Status.ACCEPTED_BY_PROVIDER,
    )
    if session.status not in cancellable:
        raise InvalidStateTransitionError(
            f"Cannot cancel session in '{session.status}' state."
        )

    ended_by = (
        ConsultationSession.EndedBy.USER
        if actor.id == session.user_id
        else ConsultationSession.EndedBy.PROVIDER
    )
    session.status = ConsultationSession.Status.CANCELLED
    session.ended_at = timezone.now()
    session.ended_by = ended_by
    session.end_reason = f'Cancelled by {ended_by}'
    session.save(
        update_fields=['status', 'ended_at', 'ended_by', 'end_reason', 'updated_at']
    )
    return session


@transaction.atomic
def bill_session(
    *,
    session_id: int,
    actor: User | None = None,
    elapsed_minutes: int | None = None,
    as_of: datetime | None = None,
) -> BillingResult:
    """
    Synchronously bill elapsed whole minutes for an active (in_progress) session.

    - Prevents double-charging any minute via SessionBillingRecord + WalletTransaction idempotency.
    - If wallet cannot cover the next billable minute, keeps wallet non-negative and
      automatically marks the session completed with ended_by='system', end_reason='Insufficient Balance'.
    """
    session = _get_locked_session(session_id)

    if actor is not None and not actor.is_staff:
        if actor.id not in (session.user_id, session.provider_id):
            raise SessionPermissionError('You do not have permission to bill this session.')

    if session.status != ConsultationSession.Status.IN_PROGRESS:
        raise InvalidStateTransitionError(
            f"Cannot bill session in '{session.status}' state. "
            "Only 'in_progress' sessions can be billed."
        )

    wallet = Wallet.objects.select_for_update().get(user=session.user)
    effective_now = as_of or timezone.now()
    real_elapsed_seconds = (
        max(0, int((effective_now - session.started_at).total_seconds()))
        if session.started_at
        else 0
    )

    if elapsed_minutes is not None:
        if elapsed_minutes < 0:
            raise SessionServiceError('elapsed_minutes must be non-negative.')
        target_minutes = elapsed_minutes
        effective_elapsed_seconds = max(real_elapsed_seconds, target_minutes * 60)
    else:
        target_minutes = real_elapsed_seconds // 60
        effective_elapsed_seconds = real_elapsed_seconds

    newly_billed_minutes = 0
    newly_billed_amount = Decimal('0.00')
    auto_ended = False

    for minute_num in range(1, target_minutes + 1):
        if SessionBillingRecord.objects.filter(
            session=session,
            minute_number=minute_num,
        ).exists():
            continue

        idempotency_key = f'session:{session.id}:minute:{minute_num}'
        try:
            wallet, charged = debit_wallet(
                user=session.user,
                amount=session.per_minute_cost,
                idempotency_key=idempotency_key,
                description=f'Session #{session.id} minute {minute_num}',
            )
        except InsufficientWalletBalanceError:
            auto_ended = True
            session.status = ConsultationSession.Status.COMPLETED
            session.ended_at = effective_now
            session.ended_by = ConsultationSession.EndedBy.SYSTEM
            session.end_reason = 'Insufficient Balance'
            break

        if charged:
            try:
                SessionBillingRecord.objects.create(
                    session=session,
                    minute_number=minute_num,
                    amount=session.per_minute_cost,
                )
            except IntegrityError:
                continue

            session.billed_minutes += 1
            session.total_billed_amount += session.per_minute_cost
            newly_billed_minutes += 1
            newly_billed_amount += session.per_minute_cost

    session.actual_talk_seconds = max(
        session.actual_talk_seconds,
        effective_elapsed_seconds,
        session.billed_minutes * 60,
    )
    session.save(
        update_fields=[
            'status',
            'ended_at',
            'ended_by',
            'end_reason',
            'billed_minutes',
            'total_billed_amount',
            'actual_talk_seconds',
            'updated_at',
        ]
    )

    wallet.refresh_from_db()
    return BillingResult(
        session=session,
        wallet_balance=wallet.balance,
        newly_billed_minutes=newly_billed_minutes,
        newly_billed_amount=newly_billed_amount,
        auto_ended=auto_ended,
    )
