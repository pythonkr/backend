from typing import ClassVar

from core.const.serializer import COMMON_ADMIN_FIELDS
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from event.sponsor.models import Sponsor, SponsorTag, SponsorTier
from rest_framework import serializers


class SponsorTierAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class Meta:
        model = SponsorTier
        fields = COMMON_ADMIN_FIELDS + ("event", "name_ko", "name_en", "order")


class SponsorTagAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class Meta:
        model = SponsorTag
        fields = COMMON_ADMIN_FIELDS + ("event", "name_ko", "name_en", "color")
        extra_kwargs: ClassVar = {"color": {"allow_blank": False}}


_LOGO_KO_REQUIRED = "한국어 로고는 비울 수 없습니다. 영어 로고만 비울 수 있습니다."


class SponsorAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    tiers = serializers.PrimaryKeyRelatedField(many=True, queryset=SponsorTier.objects.filter_active())
    tags = serializers.PrimaryKeyRelatedField(many=True, queryset=SponsorTag.objects.filter_active())

    class Meta:
        model = Sponsor
        fields = COMMON_ADMIN_FIELDS + (
            "event",
            "logo_ko",
            "logo_en",
            "name_ko",
            "name_en",
            "description_ko",
            "description_en",
            "tiers",
            "tags",
            "fixed_at",
        )
        # modeltranslation 은 번역 칸을 비울 수 있게 만들지만, 기본 logo 칸이 한국어 값을 따라가 비우면 저장되지 않는다.
        extra_kwargs: ClassVar = {
            "logo_ko": {
                "required": True,
                "allow_null": False,
                "error_messages": {"required": _LOGO_KO_REQUIRED, "null": _LOGO_KO_REQUIRED},
            }
        }

    def validate(self, attrs: dict) -> dict:
        event = attrs.get("event") or self.instance.event
        errors = {}
        for field, label in (("tiers", "후원 등급"), ("tags", "태그")):
            chosen = (
                attrs[field] if field in attrs else list(getattr(self.instance, field).all()) if self.instance else []
            )
            if any(item.event_id != event.id for item in chosen):
                errors[field] = f"후원사와 같은 행사의 {label}만 고를 수 있습니다."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
