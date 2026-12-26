from django.db.models import Exists, OuterRef, QuerySet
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
    recipient = filters.CharFilter(field_name="sent_to_list__recipient", lookup_expr="icontains", distinct=True)
    has_failed = filters.BooleanFilter(method="filter_has_failed")

    def filter_has_failed(self, queryset: QuerySet, name: str, value: bool) -> QuerySet:
        sent_to_class = queryset.model.sent_to_class
        failed = Exists(
            sent_to_class.objects.filter(
                history=OuterRef("pk"), status=NotificationStatus.FAILED, deleted_at__isnull=True
            )
        )
        return queryset.filter(failed if value else ~failed)
