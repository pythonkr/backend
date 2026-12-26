from core.util.drf_serializer import extract_jsonschema_from_serializer
from rest_framework import serializers


class _Sample(serializers.Serializer):
    flag = serializers.SerializerMethodField()
    count = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    untyped = serializers.SerializerMethodField()

    def get_flag(self, obj: object) -> bool:
        return True

    def get_count(self, obj: object) -> int:
        return 0

    def get_reason(self, obj: object) -> str | None:
        return None

    def get_untyped(self, obj):  # type: ignore[no-untyped-def]
        return {}


def test_method_field_schema_follows_return_annotation():
    props = extract_jsonschema_from_serializer(_Sample())["properties"]

    assert (props["flag"]["type"], props["count"]["type"], props["reason"]["type"]) == (
        "boolean",
        "integer",
        ["string", "null"],
    )
    assert props["untyped"]["type"] == "string"
