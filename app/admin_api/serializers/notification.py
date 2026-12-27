from json import loads as json_loads
from typing import Any, ClassVar

from core.const.serializer import COMMON_ADMIN_FIELDS
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from django.template import TemplateSyntaxError
from drf_spectacular.utils import extend_schema_field
from notification.channels import NotificationChannel, get_template_delete_blocked_reason, is_auto_send_template
from notification.failures import FailureCategory
from notification.models import (
    EmailNotificationHistory,
    EmailNotificationHistorySentTo,
    EmailNotificationTemplate,
    NHNCloudKakaoAlimTalkNotificationHistory,
    NHNCloudKakaoAlimTalkNotificationHistorySentTo,
    NHNCloudKakaoAlimTalkNotificationTemplate,
    NHNCloudSMSNotificationHistory,
    NHNCloudSMSNotificationHistorySentTo,
    NHNCloudSMSNotificationTemplate,
)
from notification.models.base import (
    NotificationHistoryBase,
    NotificationHistorySentToBase,
    NotificationStatus,
    NotificationTemplateBase,
    UnhandledVariableHandling,
)
from notification.recipients import get_own_contact, get_recipient_error, get_recipient_identity, normalize_recipient
from rest_framework import serializers
from user.models import UserExt


def require_own_contact(channel: NotificationChannel, user: UserExt, field: str) -> str:
    if own := get_own_contact(channel, user):
        if error := get_recipient_error(channel, own):
            raise serializers.ValidationError({field: f"계정에 저장한 연락처로 시험 발송할 수 없습니다: {error}"})
        return own
    if channel is NotificationChannel.EMAIL:
        raise serializers.ValidationError({field: "계정에 이메일이 없어 시험 발송을 받을 수 없습니다."})
    raise serializers.ValidationError({field: "계정에 휴대폰 번호를 먼저 등록해 주세요."})


def _validate_template_data(value: str, template_class: type[NotificationTemplateBase]) -> str:
    # 에디터가 컴파일된 HTML을 통째로 넣는 실수를 발송 시점이 아니라 저장 시점에 잡는다.
    try:
        parsed = json_loads(value)
    except ValueError as e:
        raise serializers.ValidationError("올바른 JSON이 아닙니다.") from e

    if not isinstance(parsed, dict):
        raise serializers.ValidationError('JSON object여야 합니다. (예: {"title": "제목", "body": "<html>...</html>"})')

    if missing := sorted(k for k in template_class.required_data_keys if not str(parsed.get(k) or "").strip()):
        raise serializers.ValidationError(f"다음 key가 비어 있습니다: {missing}")

    try:
        _ = template_class(data=value).template_variables
    except TemplateSyntaxError as e:
        raise serializers.ValidationError(f"템플릿 문법이 올바르지 않습니다: {e}") from e

    return value


# ---- SentTo nested ----------------------------------------------------------


class _NotiHistorySentToAdminSerializerBase(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    failure_category = serializers.SerializerMethodField()

    class Meta:
        fields = COMMON_ADMIN_FIELDS + (
            "recipient",
            "dedupe_key",
            "context",
            "status",
            "failure_reason",
            "failure_category",
        )
        read_only_fields = (*COMMON_ADMIN_FIELDS, "status", "failure_reason")

    @extend_schema_field(serializers.ChoiceField(choices=FailureCategory.choices, allow_null=True))
    def get_failure_category(self, obj: NotificationHistorySentToBase) -> str | None:
        return obj.failure_category if obj.status == NotificationStatus.FAILED else None


class EmailNotificationHistorySentToAdminSerializer(_NotiHistorySentToAdminSerializerBase):
    class Meta(_NotiHistorySentToAdminSerializerBase.Meta):
        model = EmailNotificationHistorySentTo


class NHNCloudSMSNotificationHistorySentToAdminSerializer(_NotiHistorySentToAdminSerializerBase):
    class Meta(_NotiHistorySentToAdminSerializerBase.Meta):
        model = NHNCloudSMSNotificationHistorySentTo


class NHNCloudKakaoAlimTalkNotificationHistorySentToAdminSerializer(_NotiHistorySentToAdminSerializerBase):
    class Meta(_NotiHistorySentToAdminSerializerBase.Meta):
        model = NHNCloudKakaoAlimTalkNotificationHistorySentTo


# ---- History --------------------------------------------------------------


_IS_AUTOMATIC_HELP = "운영자가 아니라 시스템이 보낸 발송 (자동 메일·운영 스크립트)"


class _NotiHistoryAdminSerializerBase(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    channel: ClassVar[NotificationChannel]

    class SummarySerializer(serializers.Serializer):
        created = serializers.IntegerField(read_only=True)
        sending = serializers.IntegerField(read_only=True)
        sent = serializers.IntegerField(read_only=True)
        failed = serializers.IntegerField(read_only=True)

    template_code = serializers.CharField(read_only=True)
    template_title = serializers.CharField(source="template.title", read_only=True, default="")
    sent_to_status_summary = SummarySerializer(read_only=True)
    is_automatic = serializers.BooleanField(read_only=True, help_text=_IS_AUTOMATIC_HELP)

    class Meta:
        fields = COMMON_ADMIN_FIELDS + (
            "template",
            "template_code",
            "template_title",
            "template_data",
            "sent_from",
            "sent_to_list",
            "sent_to_status_summary",
            "is_automatic",
            "is_test",
        )

    def validate_template_data(self, value: str) -> str:
        return _validate_template_data(value, self.Meta.model.template_class) if value else value

    def _get_template(self, data: dict[str, Any]) -> NotificationTemplateBase:
        # template이 명시되지 않은 templateless 경로면 transient (unsaved) template_class 인스턴스로 폴백.
        # Kakao는 template이 required + template_data/sent_from이 read-only라 or 우측이 실행되지 않음.
        return data.get("template") or self.Meta.model.template_class(
            data=data.get("template_data") or "",
            sent_from=data.get("sent_from") or "",
        )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        template_variables = self._get_template(attrs).template_variables
        seen: set[tuple[str, str]] = set()
        errors: list[dict[str, list[str]]] = []

        # 하나라도 잘못되면 아무에게도 보내지 않는다 — 일부만 나가면 고친 뒤 다시 보낼 때 중복 발송된다.
        for sent_to in attrs["sent_to_list"]:
            error: dict[str, list[str]] = {}
            sent_to["recipient"] = normalize_recipient(self.channel, sent_to["recipient"])
            identity = (get_recipient_identity(sent_to["recipient"]), sent_to.get("dedupe_key", ""))
            if message := get_recipient_error(self.channel, sent_to["recipient"]):
                error["recipient"] = [message]
            elif identity in seen:
                error["recipient"] = ["같은 수신자가 이미 목록에 있습니다."]
            if not isinstance(context := sent_to.get("context", {}), dict):
                error["context"] = ["JSON object여야 합니다."]
            elif missing := sorted(template_variables - context.keys()):
                error["context"] = [f"템플릿 변수가 없습니다: {', '.join(missing)}"]
            seen.add(identity)
            errors.append(error)

        if any(errors):
            raise serializers.ValidationError({"sent_to_list": errors})
        if attrs.get("is_test"):
            self._validate_test_recipients(attrs["sent_to_list"])
        return attrs

    def _validate_test_recipients(self, sent_to_list: list[dict[str, Any]]) -> None:
        # 시험 발송 표시는 실제 대상에게 보낸 발송을 가리지 않도록 본인 연락처로만 허용한다.
        own = require_own_contact(self.channel, self.context["request"].user, "is_test")
        if any(get_recipient_identity(s["recipient"]) != get_recipient_identity(own) for s in sent_to_list):
            raise serializers.ValidationError({"is_test": "시험 발송은 본인 연락처로만 보낼 수 있습니다."})

    def create(self, validated_data: dict[str, Any]) -> NotificationHistoryBase:
        history = self.Meta.model.objects.create_for_recipients(
            template=self._get_template(validated_data),
            recipients=validated_data["sent_to_list"],
            is_test=validated_data.get("is_test", False),
        )
        history.send()
        return self.Meta.model.objects.prefetch_sent_to_list().get(pk=history.pk)

    def retry(self, statuses: list[NotificationStatus], sent_to_id: str | None = None) -> None:
        if not (self.instance and self.instance.pk):
            raise ValueError("인스턴스가 저장된 후에만 retry할 수 있습니다.")

        self.instance.retry(sent_to_id=sent_to_id, statuses=statuses)
        self.instance.refresh_from_db()


class _NotiHistoryListAdminSerializerBase(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    # 목록 전용 — 본문 스냅샷(template_data)과 수신자 전체(sent_to_list)를 빼고 상태 요약만 남긴다.
    template_code = serializers.CharField(read_only=True)
    template_title = serializers.CharField(source="template.title", read_only=True, default="")
    sent_to_status_summary = _NotiHistoryAdminSerializerBase.SummarySerializer(read_only=True)
    recipient_count = serializers.SerializerMethodField()
    first_recipient = serializers.CharField(read_only=True, allow_null=True)
    is_automatic = serializers.BooleanField(read_only=True, help_text=_IS_AUTOMATIC_HELP)

    class Meta:
        fields = read_only_fields = COMMON_ADMIN_FIELDS + (
            "template",
            "template_code",
            "template_title",
            "sent_from",
            "sent_to_status_summary",
            "recipient_count",
            "first_recipient",
            "is_automatic",
            "is_test",
        )

    def get_recipient_count(self, obj: NotificationHistoryBase) -> int:
        return sum(obj.sent_to_status_summary.values())


class EmailNotificationHistoryListAdminSerializer(_NotiHistoryListAdminSerializerBase):
    class Meta(_NotiHistoryListAdminSerializerBase.Meta):
        model = EmailNotificationHistory


class NHNCloudSMSNotificationHistoryListAdminSerializer(_NotiHistoryListAdminSerializerBase):
    class Meta(_NotiHistoryListAdminSerializerBase.Meta):
        model = NHNCloudSMSNotificationHistory


class NHNCloudKakaoAlimTalkNotificationHistoryListAdminSerializer(_NotiHistoryListAdminSerializerBase):
    class Meta(_NotiHistoryListAdminSerializerBase.Meta):
        model = NHNCloudKakaoAlimTalkNotificationHistory


class EmailNotificationHistoryAdminSerializer(_NotiHistoryAdminSerializerBase):
    channel = NotificationChannel.EMAIL

    template = serializers.PrimaryKeyRelatedField(
        queryset=EmailNotificationTemplate.objects.filter_active(),
        required=False,
        allow_null=True,
    )
    # 모델은 base에서 max_length=256 CharField — Email 채널은 EmailField 검증 + RFC 길이 254 적용.
    sent_from = serializers.EmailField(max_length=254, required=False, default="")
    sent_to_list = EmailNotificationHistorySentToAdminSerializer(many=True, allow_empty=False)

    class Meta(_NotiHistoryAdminSerializerBase.Meta):
        model = EmailNotificationHistory
        extra_kwargs = {"template_data": {"required": False, "default": ""}}


class NHNCloudSMSNotificationHistoryAdminSerializer(_NotiHistoryAdminSerializerBase):
    channel = NotificationChannel.NHN_CLOUD_SMS

    template = serializers.PrimaryKeyRelatedField(
        queryset=NHNCloudSMSNotificationTemplate.objects.filter_active(),
        required=False,
        allow_null=True,
    )
    # SMS 발신번호는 최대 13자리.
    sent_from = serializers.CharField(max_length=13, required=False, default="")
    sent_to_list = NHNCloudSMSNotificationHistorySentToAdminSerializer(many=True, allow_empty=False)

    class Meta(_NotiHistoryAdminSerializerBase.Meta):
        model = NHNCloudSMSNotificationHistory
        extra_kwargs = {"template_data": {"required": False, "default": ""}}


class NHNCloudKakaoAlimTalkNotificationHistoryAdminSerializer(_NotiHistoryAdminSerializerBase):
    channel = NotificationChannel.NHN_CLOUD_KAKAO_ALIMTALK

    template = serializers.PrimaryKeyRelatedField(
        queryset=NHNCloudKakaoAlimTalkNotificationTemplate.objects.filter_active(),
        required=True,  # Kakao 알림톡은 템플릿 필수
    )
    sent_to_list = NHNCloudKakaoAlimTalkNotificationHistorySentToAdminSerializer(many=True, allow_empty=False)

    class Meta(_NotiHistoryAdminSerializerBase.Meta):
        model = NHNCloudKakaoAlimTalkNotificationHistory
        read_only_fields = ("template_data", "sent_from")  # template에서 snapshot되므로 입력 불가


# ---- Template ---------------------------------------------------------------


class _NotiTemplateAdminSerializerBase(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    template_variables = serializers.SerializerMethodField()
    is_auto_send = serializers.SerializerMethodField(
        help_text="코드로 찾아 자동으로 보내는 템플릿 (코드 변경·삭제 불가)"
    )
    delete_blocked_reason = serializers.SerializerMethodField(
        help_text="삭제할 수 없으면 그 이유, 삭제할 수 있으면 null"
    )

    class Meta:
        fields = COMMON_ADMIN_FIELDS + (
            "code",
            "title",
            "description",
            "data",
            "editor_source",
            "sent_from",
            "template_variables",
            "is_auto_send",
            "delete_blocked_reason",
        )

    def get_template_variables(self, obj: NotificationTemplateBase) -> list[str]:
        return sorted(obj.template_variables)

    def get_is_auto_send(self, obj: NotificationTemplateBase) -> bool:
        return is_auto_send_template(obj)

    def get_delete_blocked_reason(self, obj: NotificationTemplateBase) -> str | None:
        return get_template_delete_blocked_reason(obj)

    def validate_code(self, value: str) -> str:
        if self.instance is not None and value != self.instance.code and is_auto_send_template(self.instance):
            raise serializers.ValidationError("자동 발송에 쓰는 템플릿이라 코드를 바꿀 수 없습니다.")
        return value

    def validate_data(self, value: str) -> str:
        return _validate_template_data(value, self.Meta.model)

    def render(self, context: dict[str, Any]) -> str:
        return self.instance.build_preview_sent_to(context).render_as_html(undef_var=UnhandledVariableHandling.RANDOM)


class EmailNotificationTemplateAdminSerializer(_NotiTemplateAdminSerializerBase):
    sent_from = serializers.EmailField(max_length=254)

    class Meta(_NotiTemplateAdminSerializerBase.Meta):
        model = EmailNotificationTemplate


class NHNCloudKakaoAlimTalkNotificationTemplateAdminSerializer(_NotiTemplateAdminSerializerBase):
    class Meta(_NotiTemplateAdminSerializerBase.Meta):
        model = NHNCloudKakaoAlimTalkNotificationTemplate
        read_only_fields = (
            _NotiTemplateAdminSerializerBase.Meta.fields
        )  # NHN Cloud Console에서 관리되므로 모든 필드 read-only.


class NHNCloudSMSNotificationTemplateAdminSerializer(_NotiTemplateAdminSerializerBase):
    sent_from = serializers.CharField(max_length=13)

    class Meta(_NotiTemplateAdminSerializerBase.Meta):
        model = NHNCloudSMSNotificationTemplate


class _NotiTemplateListAdminSerializerBase(_NotiTemplateAdminSerializerBase):
    # 목록 전용 — 본문(data)과 에디터 소스(editor_source)를 제외한다.
    # template_variables 는 data 를 파싱해 만들므로 응답에서만 빠지고 조회 자체는 그대로다.
    class Meta(_NotiTemplateAdminSerializerBase.Meta):
        fields = read_only_fields = tuple(
            f
            for f in _NotiTemplateAdminSerializerBase.Meta.fields
            if f not in ("data", "editor_source", "delete_blocked_reason")
        )


class EmailNotificationTemplateListAdminSerializer(_NotiTemplateListAdminSerializerBase):
    class Meta(_NotiTemplateListAdminSerializerBase.Meta):
        model = EmailNotificationTemplate


class NHNCloudKakaoAlimTalkNotificationTemplateListAdminSerializer(_NotiTemplateListAdminSerializerBase):
    class Meta(_NotiTemplateListAdminSerializerBase.Meta):
        model = NHNCloudKakaoAlimTalkNotificationTemplate


class NHNCloudSMSNotificationTemplateListAdminSerializer(_NotiTemplateListAdminSerializerBase):
    class Meta(_NotiTemplateListAdminSerializerBase.Meta):
        model = NHNCloudSMSNotificationTemplate


class NotificationTemplateRenderRequestAdminSerializer(serializers.Serializer):
    context = serializers.JSONField(required=False, default=dict)


# ---- Query params -----------------------------------------------------------


class NotificationHistoryRetryRequestAdminSerializer(serializers.Serializer):
    status = serializers.ListField(
        child=serializers.ChoiceField(choices=NotificationStatus.choices),
        required=False,
        default=[NotificationStatus.FAILED],
    )


# ---- Channel → response serializer 매핑 -------------------------------------

HISTORY_ADMIN_SERIALIZER_BY_CHANNEL: dict[NotificationChannel, type[_NotiHistoryAdminSerializerBase]] = {
    serializer_class.channel: serializer_class
    for serializer_class in (
        EmailNotificationHistoryAdminSerializer,
        NHNCloudSMSNotificationHistoryAdminSerializer,
        NHNCloudKakaoAlimTalkNotificationHistoryAdminSerializer,
    )
}
