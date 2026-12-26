import types
import typing

from openapi_schema_to_json_schema import to_json_schema
from rest_framework.schemas.openapi import AutoSchema
from rest_framework.serializers import Serializer, SerializerMethodField

_HINT_TO_OPENAPI_TYPE = {bool: "boolean", int: "integer", float: "number", str: "string"}


def _method_field_schema(serializer: Serializer, field: SerializerMethodField) -> dict | None:
    # DRF AutoSchema 는 SerializerMethodField 를 반환 타입과 상관없이 string 으로 적는다.
    try:
        hint = typing.get_type_hints(getattr(serializer, field.method_name)).get("return")
    except Exception:
        return None
    args = typing.get_args(hint) if typing.get_origin(hint) in (typing.Union, types.UnionType) else (hint,)
    if len(concrete := [a for a in args if a is not type(None)]) != 1:
        return None
    if (openapi_type := _HINT_TO_OPENAPI_TYPE.get(concrete[0])) is None:
        return None
    return {"type": openapi_type, **({"nullable": True} if len(args) > len(concrete) else {})}


def extract_openapi_schema_from_serializer(serializer: Serializer) -> dict:
    schema = AutoSchema().map_serializer(serializer)
    for name, field in serializer.fields.items():
        if isinstance(field, SerializerMethodField) and name in schema.get("properties", {}):
            if typed := _method_field_schema(serializer, field):
                schema["properties"][name].update(typed)
    return schema


def extract_jsonschema_from_serializer(serializer: Serializer) -> dict:
    return to_json_schema(
        schema=extract_openapi_schema_from_serializer(serializer),
        options={"keepNotSupported": ["readOnly", "writeOnly"]},
    )
