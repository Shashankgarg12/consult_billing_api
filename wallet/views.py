from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUserRole
from wallet.models import RechargeTransaction, Wallet, WalletTransaction
from wallet.serializers import (
    RechargeCallbackSerializer,
    RechargeInitiateSerializer,
    RechargeTransactionSerializer,
    WalletSerializer,
    WalletTransactionSerializer,
)
from wallet.services import initiate_recharge, process_recharge_callback


class WalletDetailView(generics.RetrieveAPIView):
    serializer_class = WalletSerializer

    def get_object(self):
        wallet, _ = Wallet.objects.get_or_create(user=self.request.user)
        return wallet


class WalletTransactionListView(generics.ListAPIView):
    serializer_class = WalletTransactionSerializer

    def get_queryset(self):
        return WalletTransaction.objects.filter(wallet__user=self.request.user)


class RechargeListView(generics.ListAPIView):
    serializer_class = RechargeTransactionSerializer
    permission_classes = (IsUserRole,)

    def get_queryset(self):
        return RechargeTransaction.objects.filter(user=self.request.user)


class RechargeInitiateView(APIView):
    permission_classes = (IsUserRole,)

    def post(self, request):
        serializer = RechargeInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        recharge = initiate_recharge(
            user=request.user,
            amount=serializer.validated_data['amount'],
            reference=serializer.validated_data.get('reference'),
        )
        return Response(
            RechargeTransactionSerializer(recharge).data,
            status=status.HTTP_201_CREATED,
        )


class RechargeCallbackView(APIView):
    # Webhooks arrive from the mock payment provider without user JWT credentials.
    permission_classes = (permissions.AllowAny,)

    def post(self, request):
        serializer = RechargeCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = process_recharge_callback(
            reference=serializer.validated_data['reference'],
            status=serializer.validated_data['status'],
        )
        return Response(
            {
                'recharge': RechargeTransactionSerializer(result.recharge).data,
                'wallet_balance': str(result.wallet.balance),
                'already_processed': result.already_processed,
            },
            status=status.HTTP_200_OK,
        )
