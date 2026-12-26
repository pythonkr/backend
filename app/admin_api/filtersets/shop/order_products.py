from admin_api.filtersets.shop.orders import OrderSearchFilterSet, first_paid_at_subquery
from core.filter.multi_field import MultiFieldOrCharInFilter
from django.db.models import QuerySet
from django_filters import rest_framework as filters
from shop.order.models import OrderProductRelation
from shop.payment_history.models import PaymentHistory


class OrderProductRelationAdminFilterSet(OrderSearchFilterSet):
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
    tag_id = filters.BaseCSVFilter(method="filter_by_tag_id", help_text="이 참가자 분류가 붙은 주문 상품")
    import_batch = filters.UUIDFilter(field_name="order__import_batch", help_text="주문 가져오기 결과의 import_batch")

    price_min = filters.NumberFilter(field_name="price", lookup_expr="gte")
    price_max = filters.NumberFilter(field_name="price", lookup_expr="lte")

    order_id_field = "order_id"

    def filter_by_tag_id(self, qs: QuerySet[OrderProductRelation], n: str, vs: list[str]) -> QuerySet:
        # M2M join 은 행을 늘리므로 id 로 거른다.
        tagged = OrderProductRelation.objects.filter(tags__in=vs, tags__deleted_at__isnull=True).values("pk")
        return qs.filter(pk__in=tagged) if vs else qs

    @staticmethod
    def annotate(queryset: QuerySet[OrderProductRelation]) -> QuerySet[OrderProductRelation]:
        return queryset.annotate(
            order_current_status=PaymentHistory.objects.latest_per_order_field("status", outer_field="order_id"),
            order_latest_imp_id=PaymentHistory.objects.latest_per_order_field("imp_id", outer_field="order_id"),
            order_first_paid_at=first_paid_at_subquery(outer_field="order_id"),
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
            "tag_id",
            "import_batch",
        ]
