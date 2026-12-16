from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class ConsultationSession(models.Model):
    """1:1 paid consultation session managed via an explicit state machine."""

    class Status(models.TextChoices):
        UNASSIGNED = 'unassigned', 'Unassigned'
        ASSIGNED = 'assigned', 'Assigned'
        ACCEPTED_BY_PROVIDER = 'accepted_by_provider', 'Accepted by Provider'
        IN_PROGRESS = 'in_progress', 'In Progress'
        COMPLETED = 'completed', 'Completed'
        CANCELLED = 'cancelled', 'Cancelled'

    class EndedBy(models.TextChoices):
        USER = 'user', 'User'
        PROVIDER = 'provider', 'Provider'
        SYSTEM = 'system', 'System'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='user_sessions',
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='provider_sessions',
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.UNASSIGNED,
    )
    per_minute_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    cost_locked = models.BooleanField(default=False)

    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    billed_minutes = models.PositiveIntegerField(default=0)
    total_billed_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    actual_talk_seconds = models.PositiveIntegerField(default=0)

    ended_by = models.CharField(
        max_length=16,
        choices=EndedBy.choices,
        null=True,
        blank=True,
    )
    end_reason = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=Q(status='in_progress'),
                name='unique_active_in_progress_session_per_user',
            ),
            models.CheckConstraint(
                condition=Q(per_minute_cost__gt=Decimal('0.00')),
                name='session_per_minute_cost_positive',
            ),
            models.CheckConstraint(
                condition=Q(total_billed_amount__gte=Decimal('0.00')),
                name='session_total_billed_non_negative',
            ),
        ]
        ordering = ('-created_at', '-id')

    def save(self, *args, **kwargs):
        if self.pk and self.cost_locked:
            orig_cost = (
                ConsultationSession.objects.filter(pk=self.pk)
                .values_list('per_minute_cost', flat=True)
                .first()
            )
            if orig_cost is not None and orig_cost != self.per_minute_cost:
                raise ValidationError(
                    'per_minute_cost is fixed once the session starts and cannot be changed.'
                )
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f'Session#{self.pk} ({self.status})'


class SessionBillingRecord(models.Model):
    """Tracks each billed minute of a session to guarantee billing idempotency."""

    session = models.ForeignKey(
        ConsultationSession,
        on_delete=models.CASCADE,
        related_name='billing_records',
    )
    minute_number = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    billed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['session', 'minute_number'],
                name='unique_session_minute_charge',
            ),
        ]
        ordering = ('minute_number',)

    def __str__(self) -> str:
        return f'Session#{self.session_id} Minute {self.minute_number}: {self.amount}'
