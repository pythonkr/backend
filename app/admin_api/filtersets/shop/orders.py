import operator
from functools import reduce

from core.filter.multi_field import MultiFieldOrCharInFilter
from django.db.models import CharField, Exists, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Cast
from django_filters import rest_framework as filters
from shop.order.models import Order, OrderProductRelation
from shop.payment_history.models import PaymentHistory


def first_paid_at_subquery(*, outer_field: str = "pk") -> Subquery:
    return Subquery(
        PaymentHistory.objects.filter_active()
        .filter(order_id=OuterRef(outer_field))
        .order_by("created_at")
        .values("created_at")[:1]
    )


class OrderSearchFilterSet(filters.FilterSet):
    """주문 목록과 상품 단위 목록이 같은 `id_prefix`·`search` 를 쓴다. `name`·`email` 필터를 함께 선언해야 한다."""

    order_id_field: str = "id"

    id_prefix = filters.CharFilter(method="filter_by_id_prefix", help_text="주문 ID 앞부분 (예: 화면에 보이는 8자리)")
    search = filters.CharFilter(method="filter_by_search", help_text="이름·이메일·주문 ID 앞부분 중 하나라도 맞으면")

    def _with_order_id_text(self, qs: QuerySet) -> QuerySet:
        return qs.annotate(order_id_text=Cast(self.order_id_field, CharField()))

    def filter_by_id_prefix(self, qs: QuerySet, name: str, value: str) -> QuerySet:
        if not (prefix := value.strip().lower()):
            return qs
        return self._with_order_id_text(qs).filter(order_id_text__startswith=prefix)

    def filter_by_search(self, qs: QuerySet, name: str, value: str) -> QuerySet:
        if not (term := value.strip()):
            return qs
        fields = [*self.filters["name"].field_names, *self.filters["email"].field_names]
        q = reduce(
            operator.or_, (Q(**{f"{f}__icontains": term}) for f in fields), Q(order_id_text__startswith=term.lower())
        )
        return self._with_order_id_text(qs).filter(q)


class OrderAdminFilterSet(OrderSearchFilterSet):
    """admin 운영자 검색. CSV (콤마 구분) 다중 값 지원: `?name=철수,영희&status=completed,refunded`

    결제 이력 기준 조건이 있으므로 queryset 은 `annotate()` 를 거쳐야 한다.
    """

    id = filters.BaseInFilter(field_name="id")
    user_id = filters.BaseInFilter(field_name="user_id")
    user_unique_id = filters.BaseInFilter(field_name="user__unique_id")
    name = MultiFieldOrCharInFilter(
        field_names=["user__nickname_ko", "user__nickname_en", "user__username", "customer_info__name"],
        lookup_expr="icontains",
    )
    email = MultiFieldOrCharInFilter(field_names=["user__email", "customer_info__email"], lookup_expr="icontains")
    imp_id = MultiFieldOrCharInFilter(field_names=["latest_imp_id"], lookup_expr="icontains")
    status = filters.BaseCSVFilter(field_name="current_status", lookup_expr="in")

    created_at_after = filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_at_before = filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")

    first_paid_at_after = filters.DateTimeFilter(field_name="first_paid_at", lookup_expr="gte")
    first_paid_at_before = filters.DateTimeFilter(field_name="first_paid_at", lookup_expr="lte")

    status_changed_at_after = filters.DateTimeFilter(field_name="status_changed_at", lookup_expr="gte")
    status_changed_at_before = filters.DateTimeFilter(field_name="status_changed_at", lookup_expr="lte")

    product_id = filters.BaseCSVFilter(method="filter_by_active_opr_product_id")
    category_id = filters.BaseCSVFilter(method="filter_by_active_opr_category_id")
    category_group_id = filters.BaseCSVFilter(method="filter_by_active_opr_category_group_id")
    event_id = filters.BaseCSVFilter(method="filter_by_active_opr_event_id")
    tag_id = filters.BaseCSVFilter(
        method="filter_by_active_opr_tag_id", help_text="이 참가자 분류가 붙은 상품이 있는 주문"
    )
    import_batch = filters.UUIDFilter(help_text="주문 가져오기 결과의 import_batch")

    price_min = filters.NumberFilter(field_name="latest_price", lookup_expr="gte")
    price_max = filters.NumberFilter(field_name="latest_price", lookup_expr="lte")

    @staticmethod
    def annotate(queryset: QuerySet[Order]) -> QuerySet[Order]:
        return queryset.annotate(
            current_status=PaymentHistory.objects.latest_per_order_field("status"),
            latest_imp_id=PaymentHistory.objects.latest_per_order_field("imp_id"),
            latest_price=PaymentHistory.objects.latest_per_order_field("price"),
            first_paid_at=first_paid_at_subquery(),
            status_changed_at=PaymentHistory.objects.latest_per_order_field("created_at"),
        )

    def _filter_by_active_opr_exists(self, qs: QuerySet[Order], **kw: object) -> QuerySet[Order]:
        return qs.filter(Exists(OrderProductRelation.objects.filter_active().filter(order_id=OuterRef("pk"), **kw)))

    def filter_by_active_opr_product_id(self, qs: QuerySet[Order], n: str, vs: list[str]) -> QuerySet[Order]:
        return self._filter_by_active_opr_exists(qs, product_id__in=vs) if vs else qs

    def filter_by_active_opr_category_id(self, qs: QuerySet[Order], n: str, vs: list[str]) -> QuerySet[Order]:
        return self._filter_by_active_opr_exists(qs, product__category_id__in=vs) if vs else qs

    def filter_by_active_opr_category_group_id(self, qs: QuerySet[Order], n: str, v: list[str]) -> QuerySet[Order]:
        return self._filter_by_active_opr_exists(qs, product__category__group_id__in=v) if v else qs

    def filter_by_active_opr_event_id(self, qs: QuerySet[Order], n: str, vs: list[str]) -> QuerySet[Order]:
        return self._filter_by_active_opr_exists(qs, product__category__event_id__in=vs) if vs else qs

    def filter_by_active_opr_tag_id(self, qs: QuerySet[Order], n: str, vs: list[str]) -> QuerySet[Order]:
        return self._filter_by_active_opr_exists(qs, tags__in=vs, tags__deleted_at__isnull=True) if vs else qs

    class Meta:
        model = Order
        fields = [
            "id",
            "user_id",
            "user_unique_id",
            "name",
            "email",
            "imp_id",
            "status",
            "created_at_after",
            "created_at_before",
            "first_paid_at_after",
            "first_paid_at_before",
            "status_changed_at_after",
            "status_changed_at_before",
            "product_id",
            "category_id",
            "category_group_id",
            "event_id",
            "price_min",
            "price_max",
            "id_prefix",
            "search",
            "tag_id",
            "import_batch",
        ]
