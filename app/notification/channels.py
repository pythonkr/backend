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

    @classmethod
    def from_template_class(cls, template_class: type[NotificationTemplateBase]) -> "NotificationChannel":
        return next(channel for channel in cls if channel.template_class is template_class)

    @property
    def auto_send_template_codes(self) -> frozenset[str]:
        """코드로 찾아 자동으로 보내는 템플릿. 코드를 바꾸거나 지우면 자동 발송이 끊긴다."""
        return {
            NotificationChannel.EMAIL: frozenset(
                {
                    settings.NOTIFICATION.payment_completed_email_template_code,
                    # participant_portal_api.tasks 가 f"modification_audit_{status}" 로 찾는다.
                    "modification_audit_approved",
                    "modification_audit_rejected",
                }
            ),
            NotificationChannel.NHN_CLOUD_KAKAO_ALIMTALK: frozenset(
                {settings.NOTIFICATION.payment_completed_alimtalk_template_code}
            ),
        }.get(self, frozenset())

    @property
    def history_class(self) -> type[NotificationHistoryBase]:
        # Template → History reverse relation 의 related_name 이 "histories" 라는 컨벤션에 의존.
        # NotificationHistoryBase 서브클래스는 `template = ForeignKey(..., related_name="histories")` 패턴.
        return self.template_class._meta.get_field("histories").related_model
