import pytest
from notification.failures import FailureCategory, classify_failure


def _traceback(last_line: str) -> str:
    return f'Traceback (most recent call last):\n  File "x.py", line 1, in send\n{last_line}\n'


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        (
            _traceback(
                "core.external_apis.__interface__.NotificationSendError: "
                "SMS send failed: +8869=-2019 RecipientNo is invalid."
            ),
            FailureCategory.INVALID_RECIPIENT,
        ),
        (
            _traceback(
                "core.external_apis.__interface__.NotificationSendError: "
                "Alimtalk send failed: 010=-1028 Blacklist can't use more than 14 characters in template value."
            ),
            FailureCategory.REJECTED,
        ),
        (
            _traceback("smtplib.SMTPSenderRefused: (451, b'4.4.2 Timeout - closing connection.', 'a@b.c')"),
            FailureCategory.CONNECTION,
        ),
        (
            _traceback("smtplib.SMTPRecipientsRefused: {'x@y': (550, b'no such user')}"),
            FailureCategory.INVALID_RECIPIENT,
        ),
        (_traceback("httpx.ConnectTimeout: timed out"), FailureCategory.CONNECTION),
        (
            _traceback(
                "ValueError: Notification (template_code=t) rendered without required context variables: ['name']"
            ),
            FailureCategory.TEMPLATE,
        ),
        (_traceback("RuntimeError: boom"), FailureCategory.UNKNOWN),
        (None, None),
        ("", None),
    ],
)
def test_classify_failure(reason, expected):
    assert classify_failure(reason) == expected
