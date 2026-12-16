from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from accounts.models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'role', 'per_minute_rate', 'is_staff')
    fieldsets = UserAdmin.fieldsets + (
        ('Role & Rate', {'fields': ('role', 'per_minute_rate')}),
    )
