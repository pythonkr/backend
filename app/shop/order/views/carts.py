import typing

from core.authz.route_toggle import RouteToggle, route_toggle
from core.const.tag import OpenAPITag
from core.openapi.serializer_extension import EmptyObjectSerializer
from django.db import transaction
from django.db.models import Exists, OuterRef, QuerySet
from drf_spectacular.openapi import OpenApiParameter, OpenApiTypes
from drf_spectacular.utils import PolymorphicProxySerializer, extend_schema, extend_schema_view
from drf_standardized_errors.openapi_serializers import ErrorResponse403Serializer, ValidationErrorResponseSerializer
from rest_framework import exceptions, mixins, permissions, request, response, status, viewsets
from shop.order.models import Order, OrderProductRelation
from shop.order.serializers.dto import OrderDto
from shop.payment_history.models import PaymentHistory
from shop.serializers.cart_validation import ProductOrderableCheckSerializer
from user.models import UserExt


@extend_schema_view(
    list=extend_schema(
        summary="장바구니 정보 조회",
        tags=[OpenAPITag.SHOP_CART],
        responses={
            status.HTTP_200_OK: PolymorphicProxySerializer(
                component_name="CartResponse",
                serializers=[OrderDto, EmptyObjectSerializer],
                resource_type_field_name=None,
                many=False,
            ),
            status.HTTP_403_FORBIDDEN: ErrorResponse403Serializer,
        },
    ),
)
class CartViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = OrderDto
    permission_classes = [route_toggle(RouteToggle.EVENT_SEASON), permissions.AllowAny]

    def get_queryset(self) -> QuerySet[Order]:
        if not isinstance(self.request.user, UserExt):
            return Order.objects.none()

        return (
            Order.objects.filter_has_no_payment_histories()
            .with_dto_prefetches()
            .filter(user=self.request.user)
            .distinct()
        )

    def list(
        self, request: request.Request, *args: tuple[typing.Any], **kwargs: dict[str, typing.Any]
    ) -> response.Response:
        # 사용자 당 장바구니는 하나만 존재하므로, 장바구니가 여러 개일 경우 가장 최근에 생성된 장바구니를 가져옵니다.
        if cart := self.get_queryset().first():
            return response.Response(data=self.get_serializer(cart).data)
        return response.Response(data={})


@extend_schema_view(
    create=extend_schema(
        summary="장바구니에 상품 추가",
        tags=[OpenAPITag.SHOP_CART],
        responses={
            status.HTTP_201_CREATED: ProductOrderableCheckSerializer,
            status.HTTP_400_BAD_REQUEST: ValidationErrorResponseSerializer,
            status.HTTP_403_FORBIDDEN: ErrorResponse403Serializer,
        },
    ),
    destroy=extend_schema(
        summary="장바구니에서 상품 제거",
        tags=[OpenAPITag.SHOP_CART],
        parameters=[
            OpenApiParameter(
                name="order_product_rel_id",
                type=OpenApiTypes.UUID,
                location=OpenApiParameter.PATH,
                required=True,
            )
        ],
        responses={
            status.HTTP_204_NO_CONTENT: None,
            status.HTTP_403_FORBIDDEN: ErrorResponse403Serializer,
        },
    ),
)
class CartProductViewSet(mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    lookup_url_kwarg = "order_product_rel_id"
    serializer_class = ProductOrderableCheckSerializer
    permission_classes = [route_toggle(RouteToggle.EVENT_SEASON), permissions.AllowAny]

    def get_queryset(self) -> QuerySet[OrderProductRelation]:
        queryset = self._base_queryset()
        if self.action == "destroy":
            return queryset.select_for_update(of=("self",))
        return queryset

    def _base_queryset(self) -> QuerySet[OrderProductRelation]:
        if not isinstance(self.request.user, UserExt):
            return OrderProductRelation.objects.none()

        return OrderProductRelation.objects.filter_active().filter(
            ~Exists(PaymentHistory.objects.filter_active().filter(order=OuterRef("order"))),
            order__deleted_at__isnull=True,
            order__user=self.request.user,
            single_product_cart__isnull=True,
            status=OrderProductRelation.OrderProductStatus.pending,
        )

    def _lock_parent_order_for_destroy(self, order_product_rel_id: typing.Any) -> None:
        order_id = self._base_queryset().filter(id=order_product_rel_id).values_list("order_id", flat=True).first()
        if not order_id:
            raise exceptions.NotFound()

        order = Order.objects.select_for_update().filter_active().filter(id=order_id).first()
        if not order or PaymentHistory.objects.filter_active().filter(order_id=order_id).exists():
            raise exceptions.NotFound()

    @transaction.atomic
    def destroy(
        self, request: request.Request, *args: tuple[typing.Any], **kwargs: dict[str, typing.Any]
    ) -> response.Response:
        self._lock_parent_order_for_destroy(kwargs.get(self.lookup_url_kwarg))
        return super().destroy(request, *args, **kwargs)
