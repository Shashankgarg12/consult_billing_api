from decimal import Decimal

from rest_framework import serializers

from wallet.models import RechargeTransaction, Wallet, WalletTransaction


class WalletSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = Wallet
        fields = ('id', 'user', 'username', 'balance', 'updated_at')
        read_only_fields = fields


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = (
            'id',
            'transaction_type',
            'amount',
            'balance_after',
            'idempotency_key',
            'description',
            'created_at',
        )
        read_only_fields = fields


class RechargeTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RechargeTransaction
        fields = (
            'id',
            'user',
            'amount',
            'reference',
            'status',
            'created_at',
            'completed_at',
        )
        read_only_fields = fields


class RechargeInitiateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0.01'),
    )
    reference = serializers.CharField(max_length=100, required=False, allow_blank=False)


class RechargeCallbackSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=100)
    status = serializers.ChoiceField(
        choices=[
            RechargeTransaction.Status.SUCCESS,
            RechargeTransaction.Status.FAILED,
        ]
    )
