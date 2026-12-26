from core.filter.multi_field import MultiFieldOrCharFilter
from django_filters import rest_framework as filters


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
    speaker = MultiFieldOrCharFilter(
        field_names=["speakers__user__nickname_ko", "speakers__user__nickname_en", "speakers__user__username"],
        lookup_expr="icontains",
        distinct=True,
    )


class PresentationSpeakerAdminFilterSet(filters.FilterSet):
    presentation = filters.UUIDFilter(field_name="presentation_id")


class RoomScheduleAdminFilterSet(filters.FilterSet):
    room = filters.UUIDFilter(field_name="room_id")
    presentation = filters.UUIDFilter(field_name="presentation_id")
    event = filters.UUIDFilter(field_name="room__event_id")
