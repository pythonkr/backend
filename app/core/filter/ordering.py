from django.db.models import QuerySet
from rest_framework.filters import OrderingFilter
from rest_framework.request import Request
from rest_framework.views import APIView


def sortable_fields(queryset: QuerySet) -> list[str]:
    return [field.name for field in queryset.model._meta.concrete_fields] + list(queryset.query.annotations)


class AdminOrderingFilter(OrderingFilter):
    """`?ordering=-created_at,name`. 모델 칸과 목록 queryset 의 annotation 으로 정렬한다."""

    def get_valid_fields(self, queryset: QuerySet, view: APIView, context: dict | None = None) -> list[tuple[str, str]]:
        return [(name, name) for name in sortable_fields(queryset)]

    def get_ordering(self, request: Request, queryset: QuerySet, view: APIView) -> list[str] | None:
        ordering = super().get_ordering(request, queryset, view)
        # 값이 같은 행끼리 페이지마다 순서가 바뀌지 않게 pk 를 마지막에 둔다.
        if ordering and not {"pk", "-pk", "id", "-id"} & set(ordering):
            ordering = [*ordering, "pk"]
        return ordering
