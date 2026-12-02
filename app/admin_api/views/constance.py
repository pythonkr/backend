import logging

from admin_api.serializers.constance import ConstanceConfigAdminSerializer
from constance import config
from constance.models import Constance
from constance.utils import get_values
from core.authz import IsSuperUser
from core.const.tag import OpenAPITag
from django.conf import settings
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import exceptions, request, response, viewsets

slack_logger = logging.getLogger("slack_logger")


def _item(key: str, value: object) -> dict[str, object]:
    default, help_text, *_ = settings.CONSTANCE_CONFIG[key]
    return {"key": key, "value": value, "default": default, "help_text": help_text}


@extend_schema_view(
    list=extend_schema(summary="런타임 설정(constance) 목록", tags=[OpenAPITag.ADMIN_CONSTANCE]),
    partial_update=extend_schema(summary="런타임 설정(constance) 값 변경", tags=[OpenAPITag.ADMIN_CONSTANCE]),
)
class ConstanceConfigAdminViewSet(viewsets.GenericViewSet):
    queryset = Constance.objects.none()  # OpenAPI path 파라미터 타입 추론용
    permission_classes = [IsSuperUser]
    serializer_class = ConstanceConfigAdminSerializer
    lookup_field = "key"
    lookup_value_regex = "[A-Z0-9_]+"

    def list(self, request: request.Request) -> response.Response:
        items = [_item(key, value) for key, value in get_values().items()]
        return response.Response(self.get_serializer(items, many=True).data)

    def partial_update(self, request: request.Request, key: str) -> response.Response:
        if key not in settings.CONSTANCE_CONFIG:
            raise exceptions.NotFound()
        serializer = self.get_serializer(instance=_item(key, getattr(config, key)), data=request.data)
        serializer.is_valid(raise_exception=True)

        before, after = serializer.instance["value"], serializer.validated_data["value"]
        setattr(config, key, after)
        slack_logger.warning(f"constance 변경: {key} {before!r} → {after!r} (by {request.user})")
        return response.Response(self.get_serializer({**serializer.instance, "value": after}).data)
