import logging

from admin_api.models import RuntimeSettingChange
from constance import config
from django.conf import settings
from rest_framework import serializers

slack_logger = logging.getLogger("slack_logger")


class ConstanceConfigAdminSerializer(serializers.Serializer):
    key = serializers.CharField(read_only=True)
    value = serializers.JSONField()
    default = serializers.JSONField(read_only=True)
    help_text = serializers.CharField(read_only=True)
    last_changed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    last_changed_by = serializers.CharField(read_only=True, allow_null=True)

    @staticmethod
    def build_item(key: str, value: object, last_change: RuntimeSettingChange | None = None) -> dict[str, object]:
        default, help_text, *_ = settings.CONSTANCE_CONFIG[key]
        return {
            "key": key,
            "value": value,
            "default": default,
            "help_text": help_text,
            "last_changed_at": last_change.created_at if last_change else None,
            "last_changed_by": str(last_change.created_by) if last_change and last_change.created_by else None,
        }

    def validate_value(self, value: object) -> object:
        default = self.instance["default"]
        # bool 은 int 의 서브클래스라 isinstance 불가.
        if type(value) is not type(default):
            raise serializers.ValidationError(f"{type(default).__name__} 타입이어야 합니다.")
        return value

    def update(self, instance: dict[str, object], validated_data: dict[str, object]) -> dict[str, object]:
        key, before, after = instance["key"], instance["value"], validated_data["value"]
        setattr(config, key, after)
        change = RuntimeSettingChange.objects.create(key=key, before=before, after=after)
        slack_logger.warning(f"constance 변경: {key} {before!r} → {after!r} (by {self.context['request'].user})")
        return self.build_item(key, after, change)
