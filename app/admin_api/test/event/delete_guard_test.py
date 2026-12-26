import http

import pytest
from django.urls import reverse
from event.models import Event
from event.presentation.models import Presentation, PresentationCategory, PresentationType, Room, RoomSchedule
from event.sponsor.models import Sponsor, SponsorTag, SponsorTier
from model_bakery import baker


@pytest.fixture
def event(db) -> Event:
    return baker.make(Event)


@pytest.fixture
def presentation(event) -> Presentation:
    return baker.make(Presentation, type=baker.make(PresentationType, event=event))


def _in_use_cases(event: Event, presentation: Presentation) -> dict:
    room = baker.make(Room, event=event)
    baker.make(RoomSchedule, room=room, presentation=presentation)
    category = baker.make(PresentationCategory, type=presentation.type)
    presentation.categories.add(category)
    tier, tag = baker.make(SponsorTier, event=event), baker.make(SponsorTag, event=event)
    sponsor = baker.make(Sponsor, event=event)
    sponsor.tiers.add(tier)
    sponsor.tags.add(tag)
    return {
        "room": (room, "일정 1건"),
        "presentationtype": (presentation.type, "발표 1건"),
        "presentationcategory": (category, "발표 1건"),
        "sponsortier": (tier, "후원사 1건"),
        "sponsortag": (tag, "후원사 1건"),
    }


@pytest.mark.django_db
@pytest.mark.parametrize("resource", ["room", "presentationtype", "presentationcategory", "sponsortier", "sponsortag"])
def test_delete_is_rejected_while_in_use(api_client, event, presentation, resource):
    instance, usage = _in_use_cases(event, presentation)[resource]

    response = api_client.delete(reverse(f"v1:{resource}-detail", kwargs={"pk": instance.pk}))

    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    assert usage in response.json()["errors"][0]["detail"]
    instance.refresh_from_db()
    assert instance.deleted_at is None


@pytest.mark.django_db
def test_delete_succeeds_once_usages_are_deleted(api_client, event):
    room = baker.make(Room, event=event)
    schedule = baker.make(RoomSchedule, room=room, presentation=baker.make(Presentation))
    schedule.delete()

    response = api_client.delete(reverse("v1:room-detail", kwargs={"pk": room.pk}))

    assert response.status_code == http.HTTPStatus.NO_CONTENT


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["tiers", "tags"])
def test_sponsor_rejects_tier_or_tag_of_another_event(api_client, event, field):
    other_event = baker.make(Event)
    sponsor = baker.make(Sponsor, event=event)
    foreign = baker.make({"tiers": SponsorTier, "tags": SponsorTag}[field], event=other_event)

    response = api_client.patch(
        reverse("v1:sponsor-detail", kwargs={"pk": sponsor.pk}), {field: [str(foreign.pk)]}, format="json"
    )

    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    assert [e["attr"] for e in response.json()["errors"]] == [field]
    assert not getattr(sponsor, field).exists()


@pytest.mark.django_db
def test_sponsor_rejects_moving_to_event_its_tiers_do_not_belong_to(api_client, event):
    sponsor = baker.make(Sponsor, event=event)
    sponsor.tiers.add(baker.make(SponsorTier, event=event))

    response = api_client.patch(
        reverse("v1:sponsor-detail", kwargs={"pk": sponsor.pk}), {"event": str(baker.make(Event).pk)}, format="json"
    )

    assert response.status_code == http.HTTPStatus.BAD_REQUEST


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("payload", "expected"),
    [({"logo_ko": None, "logo_en": None}, 400), ({"logo_ko": None}, 400), ({"logo_en": None}, 200)],
)
def test_sponsor_korean_logo_is_required(api_client, event, payload, expected):
    sponsor = baker.make(Sponsor, event=event)

    response = api_client.patch(reverse("v1:sponsor-detail", kwargs={"pk": sponsor.pk}), payload, format="json")

    assert response.status_code == expected


@pytest.mark.django_db
def test_sponsor_cannot_be_created_without_korean_logo(api_client, event):
    tier = baker.make(SponsorTier, event=event)
    payload = {"event": str(event.id), "name_ko": "a", "name_en": "a", "tiers": [str(tier.id)], "tags": []}

    response = api_client.post("/v1/admin-api/event/sponsor/", payload, format="json")

    assert response.status_code == 400
    assert response.json()["errors"][0] == {
        "code": "required",
        "detail": "한국어 로고는 비울 수 없습니다. 영어 로고만 비울 수 있습니다.",
        "attr": "logo_ko",
    }
