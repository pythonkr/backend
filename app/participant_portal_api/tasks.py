from logging import getLogger

from allauth.account.models import EmailAddress
from celery import shared_task
from django.conf import settings
from notification.models import EmailNotificationHistory, EmailNotificationTemplate
from participant_portal_api.models import ModificationAudit

slack_logger = getLogger("slack_logger")


@shared_task(ignore_result=True)
def send_modification_audit_result_email(audit_id: str) -> None:
    try:
        _send_result_email(audit_id)
    except Exception:
        slack_logger.exception("수정 심사 결과 이메일 발송 중 예외가 발생했습니다. audit_id=%s", audit_id)


def _send_result_email(audit_id: str) -> None:
    audit = ModificationAudit.objects.filter_active().select_related("created_by", "instance_type").get(id=audit_id)
    template_code = getattr(settings.NOTIFICATION, f"modification_audit_{audit.status}_email_template_code", None)
    template = EmailNotificationTemplate.objects.filter_active().filter(code=template_code).first()

    requester = audit.requester
    recipient = requester.email
    if not recipient and (address := EmailAddress.objects.get_verified(requester)):
        recipient = address.email

    if not (template and recipient):
        slack_logger.error(
            "수정 심사 결과 이메일을 보내지 못했습니다. audit_id=%s template_code=%s template=%s recipient=%s",
            audit_id,
            template_code,
            bool(template),
            bool(recipient),
        )
        return

    EmailNotificationHistory.objects.create_for_recipients(
        template=template,
        recipients=[{"recipient": recipient, "context": audit.build_notification_context()}],
    ).send()
