from core.external_apis.__interface__ import NotificationRecipientError, NotificationSendError

INVALID_RECIPIENT_RESULT_CODE = -2019


def send_results_error(prefix: str, failed: list[dict]) -> NotificationSendError:
    detail = "; ".join(f"{r.get('recipientNo')}={r.get('resultCode')} {r.get('resultMessage')}" for r in failed)
    invalid_recipient = any(r.get("resultCode") == INVALID_RECIPIENT_RESULT_CODE for r in failed)
    return (NotificationRecipientError if invalid_recipient else NotificationSendError)(f"{prefix}: {detail}")
