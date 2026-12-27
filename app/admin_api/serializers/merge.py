from __future__ import annotations

from core.const.serializer import COMMON_ADMIN_FIELDS
from core.openapi.ui_hints import admin_route_for_model
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from core.serializer.pk_related_serializer_field import PrimaryKeyRelatedSerializerField
from django.db.transaction import atomic
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from user.models import UserExt
from user.models.merge import MergeError, UserMergeHistory, UserMergeObject


class UserMergeHistoryListAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class UserMergeHistoryUserAdminSerializer(serializers.ModelSerializer):
        str_repr = serializers.CharField(source="__str__", read_only=True)

        class Meta:
            model = UserExt
            fields = ("id", "username", "email", "nickname", "is_active", "str_repr")

    source = PrimaryKeyRelatedSerializerField(
        queryset=UserExt.objects.all(), serializer=UserMergeHistoryUserAdminSerializer
    )
    target = PrimaryKeyRelatedSerializerField(
        queryset=UserExt.objects.all(), serializer=UserMergeHistoryUserAdminSerializer
    )
    is_self_merge = serializers.BooleanField(read_only=True)

    class Meta:
        model = UserMergeHistory
        fields = COMMON_ADMIN_FIELDS + ("source", "target", "is_self_merge", "reverted_at")

    def validate(self, attrs: dict) -> dict:
        if attrs["source"] == attrs["target"]:
            raise serializers.ValidationError({"target": MergeError("same_account").localized(en=False)})
        try:
            UserMergeHistory.assert_emails_mergeable(attrs["source"], attrs["target"])
        except MergeError as e:
            raise serializers.ValidationError({"detail": e.localized(en=False)}) from e
        return attrs

    def create(self, validated_data: dict) -> UserMergeHistory:
        try:
            with atomic():
                history = super().create(validated_data)
                history.merge()
        except MergeError as e:
            raise serializers.ValidationError({"detail": e.localized(en=False)}) from e
        return history


class UserMergeHistoryAdminSerializer(UserMergeHistoryListAdminSerializer):
    class UserMergeObjectAdminSerializer(serializers.ModelSerializer):
        target_type_app = serializers.CharField(read_only=True)
        target_type_resource = serializers.CharField(read_only=True)

        class Meta:
            model = UserMergeObject
            fields = ("id", "target_type_app", "target_type_resource", "target_id", "field_names")

    merged_objects = UserMergeObjectAdminSerializer(many=True, read_only=True)

    class Meta(UserMergeHistoryListAdminSerializer.Meta):
        fields = UserMergeHistoryListAdminSerializer.Meta.fields + ("merged_objects",)


class UserMergePreviewAdminSerializer(UserMergeHistoryAdminSerializer):
    class UserMergeSkippedObjectAdminSerializer(serializers.Serializer):
        target_type_app = serializers.CharField()
        target_type_resource = serializers.CharField()
        target_id = serializers.CharField()
        field_names = serializers.ListField(child=serializers.CharField())

    skipped_objects = serializers.SerializerMethodField(
        help_text="대상 계정에 같은 데이터가 있어 옮기지 않고 원래 계정에 남는 행"
    )

    class Meta(UserMergeHistoryAdminSerializer.Meta):
        fields = UserMergeHistoryAdminSerializer.Meta.fields + ("skipped_objects",)

    @extend_schema_field(UserMergeSkippedObjectAdminSerializer(many=True))
    def get_skipped_objects(self, obj: UserMergeHistory) -> list[dict]:
        return [
            {
                "target_type_app": (route := admin_route_for_model(type(row)))["app"],
                "target_type_resource": route["resource"],
                "target_id": str(row.pk),
                "field_names": field_names,
            }
            for row, field_names in obj.skipped_rows.values()
        ]
