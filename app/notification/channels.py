from django.conf import settings
from django.db import models
from notification.models.base import NotificationHistoryBase, NotificationTemplateBase
from notification.models.email import EmailNotificationTemplate
from notification.models.nhn_cloud_kakao_alimtalk import NHNCloudKakaoAlimTalkNotificationTemplate
from notification.models.nhn_cloud_sms import NHNCloudSMSNotificationTemplate


class NotificationChannel(models.TextChoices):
    EMAIL = "email", "Email"
    NHN_CLOUD_SMS = "nhn_cloud_sms", "NHN Cloud SMS"
    NHN_CLOUD_KAKAO_ALIMTALK = "nhn_cloud_kakao_alimtalk", "NHN Cloud Kakao Alimtalk"

    @property
    def template_class(self) -> type[NotificationTemplateBase]:
        return {
            NotificationChannel.EMAIL: EmailNotificationTemplate,
            NotificationChannel.NHN_CLOUD_SMS: NHNCloudSMSNotificationTemplate,
            NotificationChannel.NHN_CLOUD_KAKAO_ALIMTALK: NHNCloudKakaoAlimTalkNotificationTemplate,
        }[self]

    @property
    def history_class(self) -> type[NotificationHistoryBase]:
        # Template → History reverse relation 의 related_name 이 "histories" 라는 컨벤션에 의존.
        # NotificationHistoryBase 서브클래스는 `template = ForeignKey(..., related_name="histories")` 패턴.
        return self.template_class._meta.get_field("histories").related_model


# 코드로 찾아 자동으로 보내는 템플릿. 코드를 바꾸거나 지우면 자동 발송이 끊긴다.
AUTO_SEND_TEMPLATE_CODES: dict[type[NotificationTemplateBase], frozenset[str]] = {
    EmailNotificationTemplate: frozenset(
        {
            settings.NOTIFICATION.payment_completed_email_template_code,
            settings.NOTIFICATION.modification_audit_approved_email_template_code,
            settings.NOTIFICATION.modification_audit_rejected_email_template_code,
        }
    ),
    NHNCloudKakaoAlimTalkNotificationTemplate: frozenset(
        {settings.NOTIFICATION.payment_completed_alimtalk_template_code}
    ),
}


def is_auto_send_template(template: NotificationTemplateBase) -> bool:
    return template.code in AUTO_SEND_TEMPLATE_CODES.get(type(template), frozenset())
