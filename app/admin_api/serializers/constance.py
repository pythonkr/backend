from rest_framework import serializers


class ConstanceConfigAdminSerializer(serializers.Serializer):
    key = serializers.CharField(read_only=True)
    value = serializers.JSONField()
    default = serializers.JSONField(read_only=True)
    help_text = serializers.CharField(read_only=True)
    last_changed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    last_changed_by = serializers.CharField(read_only=True, allow_null=True)

    def validate_value(self, value: object) -> object:
        default = self.instance["default"]
        # bool 은 int 의 서브클래스라 isinstance 불가.
        if type(value) is not type(default):
            raise serializers.ValidationError(f"{type(default).__name__} 타입이어야 합니다.")
        return value
