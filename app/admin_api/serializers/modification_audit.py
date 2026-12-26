import typing
import unicodedata

from core.serializer.json_schema_serializer import JsonSchemaSerializer
from django.db import transaction
from event.presentation.models import Presentation, PresentationSpeaker
from participant_portal_api.models import ModificationAudit, ModificationAuditComment
from participant_portal_api.tasks import send_modification_audit_result_email
from rest_framework import serializers
from user.models import UserExt


def _notify_result(audit: ModificationAudit) -> None:
    # robust: 심사 결과는 이미 저장됐으므로 발송 예약 실패가 응답을 500 으로 만들지 않게 한다.
    transaction.on_commit(lambda: send_modification_audit_result_email.delay(str(audit.id)), robust=True)


class ModificationAuditResponseAdminSerializer(JsonSchemaSerializer, serializers.ModelSerializer):
    class ModificationAuditCommentAdminSerializer(serializers.ModelSerializer):
        class ModificationAuditCommentAdminUserSerializer(serializers.ModelSerializer):
            class Meta:
                model = UserExt
                fields = read_only_fields = ("id", "nickname", "is_superuser")

        created_by = ModificationAuditCommentAdminUserSerializer(read_only=True)

        class Meta:
            model = ModificationAuditComment
            fields = read_only_fields = ("id", "content", "created_at", "created_by", "updated_at")

    class ModificationAuditResponseInstanceAdminSerializer(serializers.Serializer):
        model = serializers.CharField(source="instance_type.model")
        app = serializers.SerializerMethodField(read_only=True)
        id = serializers.CharField(source="instance_id")

        class Meta:
            fields = read_only_fields = ("model", "app", "id")

        def get_app(self, obj: ModificationAudit) -> str:
            return type(obj.instance).__module__.split(".")[0]

    created_by = serializers.StringRelatedField()
    requester_id = serializers.IntegerField(
        source="requester.id", read_only=True, help_text="요청자 계정 ID (병합된 계정이면 병합 대상)"
    )
    updated_by = serializers.StringRelatedField()
    comments = ModificationAuditCommentAdminSerializer(many=True, read_only=True)
    str_repr = serializers.CharField(source="__str__", read_only=True)
    instance = ModificationAuditResponseInstanceAdminSerializer(source="*", read_only=True)

    class Meta:
        model = ModificationAudit
        fields = read_only_fields = (
            "id",
            "status",
            "created_at",
            "created_by",
            "requester_id",
            "updated_at",
            "updated_by",
            "instance",
            "modification_data",
            "comments",
            "str_repr",
        )


class ModificationAuditApprovalAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModificationAudit
        fields = read_only_fields = ("id",)

    def validate(self, attrs: dict) -> dict:
        audit = typing.cast(ModificationAudit, self.instance)
        if audit.status != ModificationAudit.Status.REQUESTED:
            raise serializers.ValidationError("심사가 진행 중인 수정 요청만 승인할 수 있습니다.")
        if isinstance(audit.instance, UserExt) and audit.instance.merged_to_id:
            raise serializers.ValidationError(
                "다른 계정에 병합된 프로필의 수정 요청은 승인할 수 없습니다. 반려해주세요."
            )

        return attrs

    def save(self, **kwargs: dict) -> ModificationAudit:
        instance: ModificationAudit = self.instance
        with transaction.atomic():
            instance.status = ModificationAudit.Status.APPROVED
            instance.apply_modification()
            instance.save()
            # 요청자 본인의 프로필이면 캐시된 값이 승인 전 상태
            instance.refresh_from_db(fields=["created_by", "updated_by"])

        _notify_result(instance)
        return instance


class ModificationAuditRejectionAdminSerializer(serializers.ModelSerializer):
    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, write_only=True)

    class Meta:
        model = ModificationAudit
        fields = ("reason",)

    def validate_reason(self, reason: str | None) -> str | None:
        if not (reason and (normalized_reason := unicodedata.normalize("NFC", reason).strip())):
            return None

        return normalized_reason

    def validate(self, attrs: dict) -> dict:
        if typing.cast(ModificationAudit, self.instance).status != ModificationAudit.Status.REQUESTED:
            raise serializers.ValidationError("심사가 진행 중인 수정 요청만 반려할 수 있습니다.")

        return attrs

    def save(self, **kwargs: dict) -> ModificationAudit:
        instance: ModificationAudit = self.instance

        if reason := self.validated_data.get("reason"):
            ModificationAuditComment.objects.create(audit=instance, content=reason)

        instance.status = ModificationAudit.Status.REJECTED
        instance.save(update_fields=["status"])
        _notify_result(instance)
        return instance


class PresentationModificationAuditPreviewAdminSerializer(serializers.ModelSerializer):
    class ModificationAuditPreviewPresentationAdminSerializer(serializers.ModelSerializer):
        class ModificationAuditPreviewPresentationSpeakerAdminSerializer(serializers.ModelSerializer):
            class ModificationAuditPreviewPresentationSpeakerUserAdminSerializer(serializers.ModelSerializer):
                class Meta:
                    model = UserExt
                    fields = ("id", "nickname_ko", "nickname_en")

            user = ModificationAuditPreviewPresentationSpeakerUserAdminSerializer()
            image_id = serializers.CharField(source="image.id", allow_null=True, required=False)

            class Meta:
                model = PresentationSpeaker
                fields = ("id", "user", "image_id", "biography_ko", "biography_en")

        type = serializers.CharField(source="type.name_ko")
        categories = serializers.SerializerMethodField()
        image_id = serializers.CharField(source="image.id", allow_null=True, required=False)
        speakers = ModificationAuditPreviewPresentationSpeakerAdminSerializer(many=True)

        class Meta:
            model = Presentation
            fields = (
                "type",
                "categories",
                "image_id",
                "title_ko",
                "title_en",
                "summary_ko",
                "summary_en",
                "description_ko",
                "description_en",
                "slideshow_url",
                "speakers",
            )

        def get_categories(self, obj: Presentation) -> list[str]:
            return [cat.name_ko for cat in obj.categories]

    modification_audit = ModificationAuditResponseAdminSerializer(source="*")
    original = ModificationAuditPreviewPresentationAdminSerializer(source="fake_original_instance")
    modified = ModificationAuditPreviewPresentationAdminSerializer(source="fake_modified_instance")

    class Meta:
        model = ModificationAudit
        fields = ("modification_audit", "original", "modified")


class UserModificationAuditPreviewAdminSerializer(serializers.ModelSerializer):
    class ModificationAuditPreviewUserAdminSerializer(serializers.ModelSerializer):
        image_id = serializers.CharField(source="image.id", allow_null=True, required=False)

        class Meta:
            model = UserExt
            fields = ("id", "username", "image_id", "email", "nickname_ko", "nickname_en")

    modification_audit = ModificationAuditResponseAdminSerializer(source="*")
    original = ModificationAuditPreviewUserAdminSerializer(source="fake_original_instance")
    modified = ModificationAuditPreviewUserAdminSerializer(source="fake_modified_instance")

    class Meta:
        model = ModificationAudit
        fields = ("modification_audit", "original", "modified")
