import enum
from collections.abc import Collection

from constance import config
from rest_framework import exceptions, permissions, request, status, views


class RouteToggle(enum.StrEnum):
    EVENT_SEASON = "EVENT_SEASON_ROUTES_ENABLED"
    PAYMENT_WEBHOOK = "PAYMENT_WEBHOOK_ENABLED"
    ORDER_HISTORY = "ORDER_HISTORY_ENABLED"


class RouteDisabled(exceptions.APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "지금은 이용할 수 없는 기능입니다. 파이콘 한국 준비위원회(pyconkr@pycon.kr)로 문의해주세요."
    default_code = "route_disabled"
    report_as_server_error = False


def route_toggle(toggle: RouteToggle, *, actions: Collection[str] | None = None) -> type[permissions.BasePermission]:
    class RouteToggleGate(permissions.BasePermission):
        def has_permission(self, request: request.Request, view: views.APIView) -> bool:
            if actions is not None and getattr(view, "action", None) not in actions:
                return True
            if not getattr(config, toggle):
                raise RouteDisabled()
            return True

    return RouteToggleGate
