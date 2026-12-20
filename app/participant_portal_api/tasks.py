from logging import getLogger

from celery import shared_task
from django.conf import settings
from notification.models import EmailNotificationHistory, EmailNotificationTemplate
from participant_portal_api.models import ModificationAudit
from user.models import UserExt

slack_logger = getLogger("slack_logger")


def _get_email(user: UserExt) -> str:
    if user.email:
        return user.email
    address = user.emailaddress_set.filter(verified=True).order_by("-primary").first()
    return address.email if address else ""


@shared_task(ignore_result=True)
def send_modification_audit_result_email(audit_id: str) -> None:
    """수정 심사의 승인·반려 결과를 요청자에게 이메일로 알린다."""
    audit = ModificationAudit.objects.filter_active().select_related("created_by").get(id=audit_id)
    template_code = {
        ModificationAudit.Status.APPROVED: settings.NOTIFICATION.modification_audit_approved_email_template_code,
        ModificationAudit.Status.REJECTED: settings.NOTIFICATION.modification_audit_rejected_email_template_code,
    }[audit.status]

    template = EmailNotificationTemplate.objects.filter_active().filter(code=template_code).first()
    recipient = _get_email(audit.created_by)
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
