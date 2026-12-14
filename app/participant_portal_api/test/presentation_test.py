import pytest
from django.utils import timezone
from event.presentation.models import Presentation, PresentationSpeaker
from model_bakery import baker
from rest_framework import status
from rest_framework.test import APIClient
from user.models import UserExt

LIST_URL = "/v1/participant-portal/presentation/"
DETAIL_URL = "/v1/participant-portal/presentation/{presentation_id}/"


@pytest.fixture
def speaker_user(db) -> UserExt:
    return UserExt.objects.create_user(username="speaker", email="speaker@example.com")


@pytest.fixture
def speaker_client(speaker_user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=speaker_user)
    return client


@pytest.fixture
def presentation(speaker_user) -> Presentation:
    presentation = baker.make(Presentation)
    baker.make(PresentationSpeaker, presentation=presentation, user=speaker_user)
    baker.make(PresentationSpeaker, presentation=presentation, user=speaker_user, deleted_at=timezone.now())
    baker.make(PresentationSpeaker, presentation=presentation)
    return presentation


def _active_own_speaker_ids(presentation: Presentation, user: UserExt) -> list[str]:
    return [str(s.id) for s in presentation.speakers.filter_active().filter(user=user)]


def test_list_returns_only_own_active_speakers(speaker_client, speaker_user, presentation):
    response = speaker_client.get(LIST_URL)

    assert response.status_code == status.HTTP_200_OK, response.data
    [item] = response.data
    assert [str(s["id"]) for s in item["speakers"]] == _active_own_speaker_ids(presentation, speaker_user)


def test_retrieve_returns_only_own_active_speakers(speaker_client, speaker_user, presentation):
    response = speaker_client.get(DETAIL_URL.format(presentation_id=presentation.id))

    assert response.status_code == status.HTTP_200_OK, response.data
    assert [str(s["id"]) for s in response.data["speakers"]] == _active_own_speaker_ids(presentation, speaker_user)
