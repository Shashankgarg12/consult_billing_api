from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from wallet.models import Wallet


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_wallet(sender, instance, created, **kwargs):
    """Ensure every user automatically gets an associated Wallet on creation."""
    if created:
        Wallet.objects.get_or_create(user=instance)
