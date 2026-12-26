from core.const.system import SYSTEM_USERNAME
from django.db.models import Exists, OuterRef, Q, QuerySet
from django_filters import rest_framework as filters
from notification.models.base import NotificationStatus


class NotificationTemplateAdminFilterSet(filters.FilterSet):
    code = filters.CharFilter(field_name="code", lookup_expr="icontains")
    title = filters.CharFilter(field_name="title", lookup_expr="icontains")


class NotificationHistoryAdminFilterSet(filters.FilterSet):
    template = filters.UUIDFilter(field_name="template_id")
    created_by__username = filters.CharFilter(field_name="created_by__username", lookup_expr="icontains")
    created_at_after = filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_at_before = filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="lte")
    recipient = filters.CharFilter(method="filter_recipient")
    has_failed = filters.BooleanFilter(method="filter_has_failed")
    is_automatic = filters.BooleanFilter(method="filter_is_automatic")

    @staticmethod
    def _has_sent_to(queryset: QuerySet, **lookups: object) -> Exists:
        # join 으로 거르면 목록의 수신자 수 집계가 맞은 행 수만큼 불어난다.
        sent_to = queryset.model.sent_to_class.objects.filter_active()
        return Exists(sent_to.filter(history=OuterRef("pk"), **lookups))

    def filter_recipient(self, queryset: QuerySet, name: str, value: str) -> QuerySet:
        return queryset.filter(self._has_sent_to(queryset, recipient__icontains=value))

    def filter_is_automatic(self, queryset: QuerySet, name: str, value: bool) -> QuerySet:
        automatic = Q(created_by__isnull=True) | Q(created_by__username=SYSTEM_USERNAME)
        return queryset.filter(automatic if value else ~automatic)

    def filter_has_failed(self, queryset: QuerySet, name: str, value: bool) -> QuerySet:
        failed = self._has_sent_to(queryset, status=NotificationStatus.FAILED)
        return queryset.filter(failed if value else ~failed)
