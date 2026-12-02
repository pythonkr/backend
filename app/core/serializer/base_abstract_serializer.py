import typing

from django.db import models
from rest_framework import serializers
from rest_framework.utils.field_mapping import get_unique_error_message
from rest_framework.validators import UniqueValidator


class BaseAbstractSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True, allow_null=True)
    created_by = serializers.StringRelatedField()
    updated_at = serializers.DateTimeField(read_only=True, allow_null=True)
    updated_by = serializers.StringRelatedField()
    deleted_at = serializers.DateTimeField(read_only=True, allow_null=True)
    deleted_by = serializers.StringRelatedField()

    str_repr = serializers.CharField(source="__str__", read_only=True)

    def build_standard_field(
        self, field_name: str, model_field: models.Field
    ) -> tuple[type[serializers.Field], dict[str, typing.Any]]:
        field_class, field_kwargs = super().build_standard_field(field_name, model_field)  # type: ignore[misc]
        if field_kwargs.get("read_only"):
            return field_class, field_kwargs

        # DRF 3.18.2+ 는 조건이 다른 필드(deleted_at)를 참조하는 단일 필드 UniqueConstraint 를 검증하지 않아
        # 중복이 DB 까지 가서 409 가 된다 — 3.17 처럼 필드 단위 400 으로 검증.
        validators = [
            UniqueValidator(
                queryset=model_field.model._default_manager.filter(constraint.condition),
                message=get_unique_error_message(model_field),
            )
            for constraint in model_field.model._meta.constraints
            if isinstance(constraint, models.UniqueConstraint)
            and constraint.condition is not None
            and tuple(constraint.fields) == (model_field.name,)
            and set(constraint.condition.referenced_base_fields) != {model_field.name}
        ]
        if validators:
            field_kwargs["validators"] = [*field_kwargs.get("validators", []), *validators]
        return field_class, field_kwargs
