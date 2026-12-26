from core.filter.multi_field import MultiFieldOrCharFilter
from django.db.models import Exists, OuterRef, Q, QuerySet
from django_filters import rest_framework as filters
from event.presentation.models import PresentationSpeaker


class PresentationTypeAdminFilterSet(filters.FilterSet):
    event = filters.UUIDFilter(field_name="event_id")
    name = filters.CharFilter(lookup_expr="icontains")


class RoomAdminFilterSet(filters.FilterSet):
    event = filters.UUIDFilter(field_name="event_id")
    name = filters.CharFilter(lookup_expr="icontains")


class PresentationCategoryAdminFilterSet(filters.FilterSet):
    type = filters.UUIDFilter(field_name="type_id")


class PresentationAdminFilterSet(filters.FilterSet):
    type = filters.UUIDFilter(field_name="type_id")
    event = filters.UUIDFilter(field_name="type__event_id")
    category = filters.BaseInFilter(field_name="categories", distinct=True)
    title = MultiFieldOrCharFilter(field_names=["title_ko", "title_en"], lookup_expr="icontains")
    speaker = filters.CharFilter(method="filter_speaker")

    def filter_speaker(self, queryset: QuerySet, name: str, value: str) -> QuerySet:
        # 응답의 speakers 처럼 활성 발표자만 본다.
        names = Q(user__nickname_ko__icontains=value) | Q(user__nickname_en__icontains=value)
        speakers = PresentationSpeaker.objects.filter_active().filter(
            names | Q(user__username__icontains=value), presentation=OuterRef("pk")
        )
        return queryset.filter(Exists(speakers))


class PresentationSpeakerAdminFilterSet(filters.FilterSet):
    presentation = filters.UUIDFilter(field_name="presentation_id")


class RoomScheduleAdminFilterSet(filters.FilterSet):
    room = filters.UUIDFilter(field_name="room_id")
    presentation = filters.UUIDFilter(field_name="presentation_id")
    event = filters.UUIDFilter(field_name="room__event_id")
