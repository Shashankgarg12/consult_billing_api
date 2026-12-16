from django.db.models import Q
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsProviderRole, IsUserRole
from consultations.models import ConsultationSession
from consultations.serializers import (
    AssignSessionSerializer,
    BillSessionSerializer,
    ConsultationSessionSerializer,
    CreateSessionSerializer,
)
from consultations.services import (
    accept_session,
    assign_session,
    bill_session,
    cancel_session,
    create_session,
    end_session,
    start_session,
)


class SessionListCreateView(generics.ListCreateAPIView):
    serializer_class = ConsultationSessionSerializer

    def get_queryset(self):
        user = self.request.user
        return (
            ConsultationSession.objects.filter(Q(user=user) | Q(provider=user))
            .select_related('user', 'provider')
            .prefetch_related('billing_records')
        )

    def create(self, request, *args, **kwargs):
        if not IsUserRole().has_permission(request, self):
            return Response(
                {'detail': IsUserRole.message},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CreateSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        session = create_session(
            user=request.user,
            per_minute_cost=serializer.validated_data.get('per_minute_cost'),
            provider_id=serializer.validated_data.get('provider_id'),
        )
        return Response(
            ConsultationSessionSerializer(session).data,
            status=status.HTTP_201_CREATED,
        )


class SessionDetailView(generics.RetrieveAPIView):
    serializer_class = ConsultationSessionSerializer

    def get_queryset(self):
        user = self.request.user
        return (
            ConsultationSession.objects.filter(Q(user=user) | Q(provider=user))
            .select_related('user', 'provider')
            .prefetch_related('billing_records')
        )


class AssignSessionView(APIView):
    permission_classes = (IsUserRole,)

    def post(self, request, pk: int):
        serializer = AssignSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        session = assign_session(
            session_id=pk,
            actor=request.user,
            provider_id=serializer.validated_data['provider_id'],
        )
        return Response(ConsultationSessionSerializer(session).data)


class AcceptSessionView(APIView):
    permission_classes = (IsProviderRole,)

    def post(self, request, pk: int):
        session = accept_session(session_id=pk, provider=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class StartSessionView(APIView):
    permission_classes = (IsUserRole,)

    def post(self, request, pk: int):
        session = start_session(session_id=pk, user=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class EndSessionView(APIView):
    def post(self, request, pk: int):
        session = end_session(session_id=pk, actor=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class CancelSessionView(APIView):
    def post(self, request, pk: int):
        session = cancel_session(session_id=pk, actor=request.user)
        return Response(ConsultationSessionSerializer(session).data)


class BillSessionView(APIView):
    def post(self, request, pk: int):
        serializer = BillSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = bill_session(
            session_id=pk,
            actor=request.user,
            elapsed_minutes=serializer.validated_data.get('elapsed_minutes'),
            as_of=serializer.validated_data.get('as_of'),
        )
        return Response(
            {
                'session': ConsultationSessionSerializer(result.session).data,
                'wallet_balance': str(result.wallet_balance),
                'newly_billed_minutes': result.newly_billed_minutes,
                'newly_billed_amount': str(result.newly_billed_amount),
                'auto_ended': result.auto_ended,
            }
        )
