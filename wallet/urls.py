from django.urls import path

from wallet.views import (
    RechargeCallbackView,
    RechargeInitiateView,
    RechargeListView,
    WalletDetailView,
    WalletTransactionListView,
)

urlpatterns = [
    path('', WalletDetailView.as_view(), name='wallet-detail'),
    path('transactions/', WalletTransactionListView.as_view(), name='wallet-transactions'),
    path('recharges/', RechargeListView.as_view(), name='recharge-list'),
    path('recharge/initiate/', RechargeInitiateView.as_view(), name='recharge-initiate'),
    path('recharge/callback/', RechargeCallbackView.as_view(), name='recharge-callback'),
]
