from decimal import Decimal

from rest_framework import serializers

from consultations.models import ConsultationSession, SessionBillingRecord


class SessionBillingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = SessionBillingRecord
        fields = ('id', 'minute_number', 'amount', 'billed_at')
        read_only_fields = fields


class ConsultationSessionSerializer(serializers.ModelSerializer):
    billing_records = SessionBillingRecordSerializer(many=True, read_only=True)
    user_username = serializers.CharField(source='user.username', read_only=True)
    provider_username = serializers.CharField(
        source='provider.username',
        read_only=True,
        default=None,
    )

    class Meta:
        model = ConsultationSession
        fields = (
            'id',
            'user',
            'user_username',
            'provider',
            'provider_username',
            'status',
            'per_minute_cost',
            'cost_locked',
            'started_at',
            'ended_at',
            'billed_minutes',
            'total_billed_amount',
            'actual_talk_seconds',
            'ended_by',
            'end_reason',
            'created_at',
            'updated_at',
            'billing_records',
        )
        read_only_fields = fields


class CreateSessionSerializer(serializers.Serializer):
    per_minute_cost = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.01'),
        required=False,
    )
    provider_id = serializers.IntegerField(required=False, min_value=1)


class AssignSessionSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(min_value=1)


class BillSessionSerializer(serializers.Serializer):
    elapsed_minutes = serializers.IntegerField(required=False, min_value=0)
    as_of = serializers.DateTimeField(required=False)
