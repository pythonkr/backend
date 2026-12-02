import ipaddress
import logging
import typing

from core.authz.route_toggle import RouteToggle, route_toggle
from core.const.tag import OpenAPITag
from core.logger.util.decorator import bad_response_slack_logger
from django.conf import settings
from drf_spectacular.utils import extend_schema
from drf_standardized_errors.openapi_serializers import ValidationErrorResponseSerializer
from rest_framework import exceptions, mixins, permissions, request, response, status, viewsets
from shop.payment_history.models import PaymentHistory, PaymentWebhookEvent
from shop.payment_history.serializers import PortOneV1WebhookRequestSerializer, PortOneV1WebhookResponseSerializer

logger = logging.getLogger(__name__)


def _is_cloudflare_ip(ip: str | None) -> bool:
    try:
        address = ipaddress.ip_address(ip or "")
    except ValueError:
        return False
    return any(address in network for network in settings.CLOUDFLARE_IP_NETWORKS)


def _get_client_ip(request: request.Request) -> str | None:
    # X-Forwarded-For 는 클라이언트가 임의 값을 앞에 끼울 수 있어 쓰지 않는다. X-Real-IP 는 nginx 가 TCP 피어로 덮어씀.
    peer = request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR")
    # 오리진은 Cloudflare 를 거치지 않고도 접근 가능하므로 피어가 Cloudflare 일 때만 CF-Connecting-IP 를 신뢰.
    if _is_cloudflare_ip(peer) and (cf_connecting_ip := request.META.get("HTTP_CF_CONNECTING_IP")):
        return cf_connecting_ip
    return peer


class PaymentHistoryViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = PaymentHistory.objects.all()
    serializer_class = PortOneV1WebhookRequestSerializer
    permission_classes = [route_toggle(RouteToggle.PAYMENT_WEBHOOK), permissions.AllowAny]

    @extend_schema(
        summary="PortOne 결제 Webhook",
        tags=[OpenAPITag.SHOP_PORTONE_WEBHOOK],
        responses={
            status.HTTP_200_OK: PortOneV1WebhookResponseSerializer,
            status.HTTP_400_BAD_REQUEST: ValidationErrorResponseSerializer,
        },
    )
    @bad_response_slack_logger(tag="PortOne 결제 결과 Webhook")
    def create(  # type: ignore[override]
        self, request: request.Request, *args: typing.Any, **kwargs: typing.Any
    ) -> response.Response:
        if not (settings.DEBUG or _get_client_ip(request) in settings.PORTONE.ip_list):
            raise exceptions.PermissionDenied()

        logger.info(f"PortOne Webhook Request: {request.data}")
        PaymentWebhookEvent.objects.create(
            event_type=PaymentWebhookEvent.EventType.WEBHOOK_RECEIVED,
            request_payload=dict(request.data),
        )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        return response.Response(data={"status": "success", "message": "일반 결제 성공"})
