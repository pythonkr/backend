from smtplib import (
    SMTPAuthenticationError,
    SMTPConnectError,
    SMTPRecipientsRefused,
    SMTPSenderRefused,
    SMTPServerDisconnected,
)

import httpx
from core.external_apis.__interface__ import NotificationRecipientError, NotificationSendError
from django.db import models
from django.template import TemplateSyntaxError


class NotificationTemplateError(ValueError):
    """템플릿 데이터나 변수가 맞지 않아 보낼 내용을 만들지 못한 경우."""


class FailureCategory(models.TextChoices):
    INVALID_RECIPIENT = "invalid_recipient", "연락처 오류"
    REJECTED = "rejected", "발송사 거부"
    CONNECTION = "connection", "연결·인증 오류"
    TEMPLATE = "template", "템플릿 오류"
    UNKNOWN = "unknown", "기타"


_CONNECTION_ERRORS = (
    httpx.TransportError,
    SMTPConnectError,
    SMTPServerDisconnected,
    SMTPAuthenticationError,
    SMTPSenderRefused,
    ConnectionError,
    TimeoutError,
)


def classify_failure(error: BaseException) -> FailureCategory:
    # SMTPRecipientsRefused 도 OSError 라 연결 오류보다 먼저 본다.
    if isinstance(error, (NotificationRecipientError, SMTPRecipientsRefused)):
        return FailureCategory.INVALID_RECIPIENT
    if isinstance(error, (NotificationTemplateError, TemplateSyntaxError)):
        return FailureCategory.TEMPLATE
    if isinstance(error, NotificationSendError):
        return FailureCategory.REJECTED
    if isinstance(error, _CONNECTION_ERRORS):
        return FailureCategory.CONNECTION
    return FailureCategory.UNKNOWN
