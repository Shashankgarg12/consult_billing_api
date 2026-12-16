from rest_framework.response import Response
from rest_framework.views import exception_handler

from consultations.services import SessionServiceError
from wallet.services import WalletServiceError


def domain_exception_handler(exc, context):
    if isinstance(exc, (WalletServiceError, SessionServiceError)):
        return Response({'detail': exc.message}, status=exc.status_code)
    return exception_handler(exc, context)
