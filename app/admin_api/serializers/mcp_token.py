from core.const.serializer import COMMON_ADMIN_FIELDS
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from rest_framework import serializers
from user.models.mcp_token import McpToken


class McpTokenAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = McpToken
        fields = COMMON_ADMIN_FIELDS + ("user", "name", "last_used_at")
        read_only_fields = ("last_used_at",)


class McpTokenIssueAdminSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False, allow_blank=True, help_text="용도 (예: 노트북 Claude)")
