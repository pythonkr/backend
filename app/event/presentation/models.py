from __future__ import annotations

import datetime
import uuid
from contextlib import suppress
from typing import ClassVar, Self

from core.models import BaseAbstractModel, BaseAbstractModelQuerySet, MarkdownField
from django.contrib.auth import get_user_model
from django.db import models
from event.models import Event
from file.models import PublicFile

User = get_user_model()


class PresentationQuerySet(BaseAbstractModelQuerySet):
    def get_all_nested_data(self):
        return (
            self.filter_active()
            .prefetch_related(
                models.Prefetch(
                    lookup="categories",
                    queryset=PresentationCategory.objects.filter_active(),
                    to_attr="_prefetched_active_categories",
                ),
                models.Prefetch(
                    lookup="speakers",
                    queryset=PresentationSpeaker.objects.filter_active().select_related("user__image", "image"),
                    to_attr="_prefetched_active_speakers",
                ),
                models.Prefetch(
                    lookup="room_schedules",
                    queryset=RoomSchedule.objects.filter_active().select_related("room"),
                    to_attr="_prefetched_active_room_schedules",
                ),
                models.Prefetch(
                    lookup="call_for_presentation_schedules",
                    queryset=CallForPresentationSchedule.objects.filter_active().select_related("presentation_type"),
                    to_attr="_prefetched_active_call_for_presentation_schedules",
                ),
            )
            .select_related("image", "public_slideshow_file", "type__event__logo")
        )


class PresentationType(BaseAbstractModel):
    choices_select_related = ("event",)
    choices_meta_schema: ClassVar[dict] = {
        "event": {"label": "이벤트", "type": "string", "filter": "select"},
    }

    event = models.ForeignKey(Event, on_delete=models.PROTECT)
    name = models.CharField(max_length=256)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "name"],
                name="uq__prst_type__event__name",
                condition=models.Q(deleted_at__isnull=True),
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.event.name}] {self.name}"

    def _choice_meta_fields(self) -> dict:
        return {"event": self.event.name}


class PresentationCategory(BaseAbstractModel):
    choices_select_related = ("type", "type__event")
    choices_meta_schema: ClassVar[dict] = {
        "type": {"label": "발표 타입", "type": "string", "filter": "select"},
        "event": {"label": "이벤트", "type": "string", "filter": "select"},
    }

    type = models.ForeignKey(PresentationType, on_delete=models.PROTECT)
    name = models.CharField(max_length=256)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["type", "name"],
                name="uq__prst_cat__type__name",
                condition=models.Q(deleted_at__isnull=True),
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def _choice_meta_fields(self) -> dict:
        return {
            "type": self.type.name,
            "event": self.type.event.name,
        }


class Presentation(BaseAbstractModel):
    choices_select_related = ("type", "type__event")
    choices_meta_schema: ClassVar[dict] = {
        "type": {"label": "발표 타입", "type": "string", "filter": "select"},
        "event": {"label": "이벤트", "type": "string", "filter": "select"},
    }

    type = models.ForeignKey(PresentationType, on_delete=models.PROTECT)
    title = models.CharField(max_length=256)
    summary = models.TextField(blank=True, default="")
    description = MarkdownField(blank=True, default="")
    image = models.ForeignKey(PublicFile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    slideshow_url = models.URLField(null=True, blank=True, default="", help_text="발표자가 제출한 발표 자료 URL")
    public_slideshow_file = models.ForeignKey(
        PublicFile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="최종 외부 공개용 발표 자료",
        related_name="+",
    )

    categories = models.ManyToManyField(to="PresentationCategory", through="PresentationCategoryRelation")
    objects: PresentationQuerySet = PresentationQuerySet.as_manager()

    def __str__(self) -> str:
        return f"[{self.type.name}] {self.title}"

    def _choice_meta_fields(self) -> dict:
        return {
            "type": self.type.name,
            "event": self.type.event.name,
        }

    def active_categories(self) -> list[PresentationCategory]:
        with suppress(AttributeError):
            return self._prefetched_active_categories
        return list(self.categories.filter_active())

    def active_speakers(self) -> list[PresentationSpeaker]:
        with suppress(AttributeError):
            return self._prefetched_active_speakers
        return list(self.speakers.filter_active())

    def active_room_schedules(self) -> list[RoomSchedule]:
        with suppress(AttributeError):
            return self._prefetched_active_room_schedules
        return list(self.room_schedules.filter_active())

    def active_call_for_presentation_schedules(self) -> list[CallForPresentationSchedule]:
        with suppress(AttributeError):
            return self._prefetched_active_call_for_presentation_schedules
        return list(self.call_for_presentation_schedules.filter_active())


class PresentationCategoryRelation(models.Model):
    presentation = models.ForeignKey(Presentation, on_delete=models.CASCADE)
    category = models.ForeignKey(PresentationCategory, on_delete=models.CASCADE)


class PresentationSpeaker(BaseAbstractModel):
    presentation = models.ForeignKey(Presentation, on_delete=models.PROTECT, related_name="speakers")
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    image = models.ForeignKey(PublicFile, on_delete=models.PROTECT, null=True, blank=True)
    biography = MarkdownField(blank=True, default="")

    @property
    def display_image(self) -> PublicFile | None:
        """발표자 이미지를 따로 등록하지 않았다면 프로필 이미지로 대체한다."""
        return self.image or self.user.image


class CallForPresentationSchedule(BaseAbstractModel):
    presentation_type = models.ForeignKey(PresentationType, on_delete=models.PROTECT)
    presentation = models.ForeignKey(
        Presentation, on_delete=models.PROTECT, related_name="call_for_presentation_schedules", null=True, blank=True
    )
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    next_call_for_presentation_schedule = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True)


class Room(BaseAbstractModel):
    choices_select_related = ("event",)
    choices_meta_schema: ClassVar[dict] = {
        "event": {"label": "이벤트", "type": "string", "filter": "select"},
        "order": {"label": "순서", "type": "number"},
    }

    event = models.ForeignKey(Event, on_delete=models.PROTECT)
    name = models.CharField(max_length=256)
    order = models.IntegerField(default=0)

    def __str__(self) -> str:
        return f"[{self.event.name}] {self.name}"

    def _choice_meta_fields(self) -> dict:
        return {"event": self.event.name, "order": self.order}


class RoomScheduleQuerySet(BaseAbstractModelQuerySet):
    def filter_conflict(self, room: Room | uuid.UUID | str, start: datetime.datetime, end: datetime.datetime) -> Self:
        qs = self

        if isinstance(room, (uuid.UUID, str)):
            qs = qs.filter(room_id=room)
        elif isinstance(room, Room):
            qs = qs.filter(room=room)

        return qs.filter(start_at__lt=end, end_at__gt=start)


class RoomSchedule(BaseAbstractModel):
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    presentation = models.ForeignKey(Presentation, on_delete=models.PROTECT, related_name="room_schedules")

    objects: RoomScheduleQuerySet = RoomScheduleQuerySet.as_manager()

    def __str__(self) -> str:
        return f"[{self.room}] {self.start_at} - {self.end_at} ({self.presentation})"


class PresentationBookmark(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="presentation_bookmarks")
    presentation = models.ForeignKey(Presentation, on_delete=models.CASCADE, related_name="bookmarks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "presentation"],
                name="uq__prst_bkmk__user__presentation",
            )
        ]

    def __str__(self) -> str:
        return f"[Bookmark] {self.user} - {self.presentation}"
