from core.filter.multi_field import MultiFieldOrCharInFilter
from django.db.models import CharField, OuterRef, Q, QuerySet
from django.db.models.functions import Cast
from django_filters import rest_framework as filters
from shop.order.models import OrderProductRelation
from shop.payment_history.models import PaymentHistory


class OrderProductRelationAdminFilterSet(filters.FilterSet):
    """주문의 결제 이력 기준 조건이 있으므로 queryset 은 `annotate()` 를 거쳐야 한다."""

    id = filters.BaseInFilter(field_name="id")
    order_id = filters.BaseInFilter(field_name="order_id")
    user_id = filters.BaseInFilter(field_name="order__user_id")
    user_unique_id = filters.BaseInFilter(field_name="order__user__unique_id")
    name = MultiFieldOrCharInFilter(
        field_names=[
            "order__user__nickname_ko",
            "order__user__nickname_en",
            "order__user__username",
            "order__customer_info__name",
            "ticket_info__name",
        ],
        lookup_expr="icontains",
    )
    email = MultiFieldOrCharInFilter(
        field_names=["order__user__email", "order__customer_info__email", "ticket_info__email"],
        lookup_expr="icontains",
    )
    imp_id = MultiFieldOrCharInFilter(field_names=["order_latest_imp_id"], lookup_expr="icontains")

    status = filters.BaseCSVFilter(field_name="status", lookup_expr="in")
    order_status = filters.BaseCSVFilter(field_name="order_current_status", lookup_expr="in")

    first_paid_at_after = filters.DateTimeFilter(field_name="order_first_paid_at", lookup_expr="gte")
    first_paid_at_before = filters.DateTimeFilter(field_name="order_first_paid_at", lookup_expr="lte")

    product_id = filters.BaseInFilter(field_name="product_id")
    category_id = filters.BaseInFilter(field_name="product__category_id")
    category_group_id = filters.BaseInFilter(field_name="product__category__group_id")
    event_id = filters.BaseInFilter(field_name="product__category__event_id")
    is_ticket = filters.BooleanFilter(field_name="product__category__is_ticket")

    price_min = filters.NumberFilter(field_name="price", lookup_expr="gte")
    price_max = filters.NumberFilter(field_name="price", lookup_expr="lte")

    # 주문 목록(OrderAdminFilterSet)의 같은 이름 조건과 맞춘다 — 주문 ID 는 이 상품이 속한 주문의 ID.
    id_prefix = filters.CharFilter(method="filter_by_id_prefix", help_text="주문 ID 앞부분")
    search = filters.CharFilter(method="filter_by_search", help_text="이름·이메일·주문 ID 앞부분 중 하나라도 맞으면")

    _SEARCH_FIELDS = (
        "order__user__nickname_ko",
        "order__user__nickname_en",
        "order__user__username",
        "order__user__email",
        "order__customer_info__name",
        "order__customer_info__email",
        "ticket_info__name",
        "ticket_info__email",
    )

    @staticmethod
    def _with_order_id_text(qs: QuerySet[OrderProductRelation]) -> QuerySet[OrderProductRelation]:
        return qs.annotate(order_id_text=Cast("order_id", CharField()))

    def filter_by_id_prefix(self, qs: QuerySet[OrderProductRelation], name: str, value: str) -> QuerySet:
        if not (prefix := value.strip().lower()):
            return qs
        return self._with_order_id_text(qs).filter(order_id_text__startswith=prefix)

    def filter_by_search(self, qs: QuerySet[OrderProductRelation], name: str, value: str) -> QuerySet:
        if not (term := value.strip()):
            return qs
        q = Q(order_id_text__startswith=term.lower())
        for field in self._SEARCH_FIELDS:
            q |= Q(**{f"{field}__icontains": term})
        return self._with_order_id_text(qs).filter(q).distinct()

    @staticmethod
    def annotate(queryset: QuerySet[OrderProductRelation]) -> QuerySet[OrderProductRelation]:
        return queryset.annotate(
            order_current_status=PaymentHistory.objects.latest_per_order_field("status", outer_field="order_id"),
            order_latest_imp_id=PaymentHistory.objects.latest_per_order_field("imp_id", outer_field="order_id"),
            order_first_paid_at=(
                PaymentHistory.objects.filter_active()
                .filter(order_id=OuterRef("order_id"))
                .order_by("created_at")
                .values("created_at")[:1]
            ),
        )

    class Meta:
        model = OrderProductRelation
        fields = [
            "id",
            "order_id",
            "user_id",
            "user_unique_id",
            "name",
            "email",
            "imp_id",
            "status",
            "order_status",
            "first_paid_at_after",
            "first_paid_at_before",
            "product_id",
            "category_id",
            "category_group_id",
            "event_id",
            "is_ticket",
            "price_min",
            "price_max",
            "id_prefix",
            "search",
        ]
