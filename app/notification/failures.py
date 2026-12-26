from re import compile as re_compile

from django.db import models

# NHN 수신번호 오류(-2019)와 SMTP 수신자 거부는 연락처를 고쳐야 한다.
_INVALID_RECIPIENT_RE = re_compile(r"=-2019 |RecipientNo is invalid|SMTPRecipientsRefused")
_CONNECTION_RE = re_compile(
    r"SMTP(?:SenderRefused|ServerDisconnected|ConnectError|AuthenticationError)|"
    r"httpx\.(?:ConnectError|ConnectTimeout|ReadTimeout|RemoteProtocolError|PoolTimeout)|TimeoutError|ConnectionError"
)
_TEMPLATE_RE = re_compile(r"required context variables|invalid template_data|TemplateSyntaxError")


class FailureCategory(models.TextChoices):
    INVALID_RECIPIENT = "invalid_recipient", "연락처 오류"
    REJECTED = "rejected", "발송사 거부"
    CONNECTION = "connection", "연결·인증 오류"
    TEMPLATE = "template", "템플릿 오류"
    UNKNOWN = "unknown", "기타"


def classify_failure(failure_reason: str | None) -> FailureCategory | None:
    """저장된 traceback 의 마지막 줄(예외 종류와 메시지)로 실패를 나눈다."""
    if not failure_reason or not (lines := failure_reason.strip().splitlines()):
        return None
    last_line = lines[-1]
    if _INVALID_RECIPIENT_RE.search(last_line):
        return FailureCategory.INVALID_RECIPIENT
    if _CONNECTION_RE.search(last_line):
        return FailureCategory.CONNECTION
    if _TEMPLATE_RE.search(last_line):
        return FailureCategory.TEMPLATE
    if "NotificationSendError" in last_line:
        return FailureCategory.REJECTED
    return FailureCategory.UNKNOWN
