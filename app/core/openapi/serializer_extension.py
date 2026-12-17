from drf_spectacular.extensions import OpenApiSerializerExtension, OpenApiSerializerFieldExtension
from rest_framework import serializers


class EmptyObjectSerializer(serializers.Serializer):
    """빈 객체(`{}`) 응답을 문서화하기 위한 serializer."""


class EmptyObjectSerializerExtension(OpenApiSerializerExtension):
    target_class = EmptyObjectSerializer

    def map_serializer(self, auto_schema, direction):  # type: ignore[no-untyped-def]
        # additionalProperties 가 없으면 spectacular 가 빈 컴포넌트로 보고 버린다.
        return {"type": "object", "additionalProperties": False}


class PrimaryKeyRelatedSerializerFieldExtension(OpenApiSerializerFieldExtension):
    """요청은 PK, 응답은 `serializer` 로 직렬화한 객체."""

    target_class = "core.serializer.pk_related_serializer_field.PrimaryKeyRelatedSerializerField"

    def map_serializer_field(self, auto_schema, direction):  # type: ignore[no-untyped-def]
        if direction == "request":
            return auto_schema._map_serializer_field(self.target, direction, bypass_extensions=True)
        return auto_schema.resolve_serializer(self.target.serializer, direction).ref
