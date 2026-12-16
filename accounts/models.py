from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator
from django.db import models


class User(AbstractUser):
    """Custom user model distinguishing standard USER and consultation PROVIDER roles."""

    class Role(models.TextChoices):
        USER = 'USER', 'User'
        PROVIDER = 'PROVIDER', 'Provider'

    role = models.CharField(
        max_length=16,
        choices=Role.choices,
        default=Role.USER,
    )
    per_minute_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text='Optional default per-minute consultation rate for providers.',
    )

    def is_provider(self) -> bool:
        return self.role == self.Role.PROVIDER

    def is_standard_user(self) -> bool:
        return self.role == self.Role.USER
