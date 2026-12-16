from django.contrib import admin

from wallet.models import RechargeTransaction, Wallet, WalletTransaction

admin.site.register(Wallet)
admin.site.register(RechargeTransaction)
admin.site.register(WalletTransaction)
