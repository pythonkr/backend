import http

import pytest
from admin_api.serializers.event.sponsor import SponsorTagAdminSerializer
from admin_api.views.event.sponsor import SponsorTagAdminViewSet
from django.urls import reverse
from event.models import Event
from event.sponsor.models import Sponsor, SponsorTag, SponsorTier
from model_bakery import baker


@pytest.fixture
def event(db) -> Event:
    return baker.make(Event)


@pytest.fixture
def sponsor_tag(db):
    return baker.make("sponsor.SponsorTag", color=None)


@pytest.mark.parametrize("color", ["#3498db", "#ABCDEF", None])
def test_admin_serializer_accepts_color(sponsor_tag, color):
    serializer = SponsorTagAdminSerializer(instance=sponsor_tag, data={"color": color}, partial=True)
    assert serializer.is_valid(), serializer.errors


@pytest.mark.parametrize("color", ["", "3498db", "#3498d", "red"])
def test_admin_serializer_rejects_invalid_color(sponsor_tag, color):
    serializer = SponsorTagAdminSerializer(instance=sponsor_tag, data={"color": color}, partial=True)
    assert not serializer.is_valid()
    assert "color" in serializer.errors


def test_admin_serializer_stores_null_color(sponsor_tag):
    serializer = SponsorTagAdminSerializer(instance=sponsor_tag, data={"color": None}, partial=True)
    assert serializer.is_valid(), serializer.errors
    tag = serializer.save()
    tag.refresh_from_db()
    assert tag.color is None


def test_json_schema_exposes_color_picker_widget():
    schema = SponsorTagAdminViewSet().get_json_schema()

    assert schema["schema"]["properties"]["color"]["type"] == ["string", "null"]
    assert "color" not in schema["schema"]["required"]
    assert schema["ui_schema"]["color"] == {"ui:widget": "color"}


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
    [
        ({"logo_ko": None, "logo_en": None}, http.HTTPStatus.BAD_REQUEST),
        ({"logo_ko": None}, http.HTTPStatus.BAD_REQUEST),
        ({"logo_en": None}, http.HTTPStatus.OK),
    ],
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

    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    assert response.json()["errors"][0] == {
        "code": "required",
        "detail": "한국어 로고는 비울 수 없습니다. 영어 로고만 비울 수 있습니다.",
        "attr": "logo_ko",
    }
