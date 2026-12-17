from drf_spectacular.extensions import OpenApiSerializerExtension, OpenApiSerializerFieldExtension
from rest_framework import serializers


class EmptyObjectSerializer(serializers.Serializer):
    pass


class EmptyObjectSerializerExtension(OpenApiSerializerExtension):
    target_class = EmptyObjectSerializer

    def map_serializer(self, auto_schema, direction):  # type: ignore[no-untyped-def]
        # additionalProperties 가 없으면 spectacular 가 컴포넌트를 버림
        return {"type": "object", "additionalProperties": False}


class PrimaryKeyRelatedSerializerFieldExtension(OpenApiSerializerFieldExtension):
    target_class = "core.serializer.pk_related_serializer_field.PrimaryKeyRelatedSerializerField"

    def map_serializer_field(self, auto_schema, direction):  # type: ignore[no-untyped-def]
        if direction == "request":
            return auto_schema._map_serializer_field(self.target, direction, bypass_extensions=True)
        return auto_schema.resolve_serializer(self.target.serializer, direction).ref
