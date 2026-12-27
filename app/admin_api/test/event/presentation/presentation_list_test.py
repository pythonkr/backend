import pytest
from event.presentation.models import (
    Presentation,
    PresentationCategory,
    PresentationSpeaker,
    PresentationType,
    Room,
    RoomSchedule,
)
from model_bakery import baker
from user.models import UserExt

LIST_URL = "/v1/admin-api/event/presentation/"


@pytest.fixture
def scheduled(db) -> Presentation:
    presentation = baker.make(Presentation, title_ko="파이썬 타입 힌트", title_en="Type hints")
    speaker = UserExt.objects.create_user(username="speaker", nickname_ko="발표자", nickname_en="Speaker")
    baker.make(PresentationSpeaker, presentation=presentation, user=speaker)
    baker.make(RoomSchedule, presentation=presentation, room=baker.make(Room, event=presentation.type.event))
    return presentation


@pytest.fixture
def unscheduled(db) -> Presentation:
    return baker.make(Presentation, title_ko="데이터 엔지니어링", title_en="Data engineering")


def _ids(response) -> set[str]:
    return {row["id"] for row in response.json()["results"]}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("params", "expected"),
    [({"title": "type"}, "scheduled"), ({"title": "데이터"}, "unscheduled"), ({"speaker": "발표"}, "scheduled")],
)
def test_presentation_list_searches_title_and_speaker(api_client, scheduled, unscheduled, params, expected):
    assert _ids(api_client.get(LIST_URL, params)) == {
        str({"scheduled": scheduled, "unscheduled": unscheduled}[expected].id)
    }


@pytest.mark.django_db
def test_presentation_list_filters_by_category(api_client, scheduled, unscheduled):
    category = baker.make(PresentationCategory, type=scheduled.type)
    scheduled.categories.add(category)

    assert _ids(api_client.get(LIST_URL, {"category": str(category.id)})) == {str(scheduled.id)}


@pytest.mark.django_db
def test_presentation_list_shows_speakers_and_schedule_state(api_client, scheduled, unscheduled):
    rows = {row["id"]: row for row in api_client.get(LIST_URL).json()["results"]}

    speaker = scheduled.speakers.get()
    assert rows[str(scheduled.id)]["speakers"] == [
        {"id": str(speaker.id), "user": speaker.user_id, "nickname_ko": "발표자", "nickname_en": "Speaker"}
    ]
    assert (rows[str(scheduled.id)]["is_scheduled"], rows[str(unscheduled.id)]["is_scheduled"]) == (True, False)


@pytest.mark.django_db
def test_presentation_list_query_count_does_not_grow(api_client, django_assert_max_num_queries):
    presentation_type = baker.make(PresentationType)
    for i in range(5):
        presentation = baker.make(Presentation, type=presentation_type)
        baker.make(PresentationSpeaker, presentation=presentation, user=UserExt.objects.create_user(username=f"u{i}"))

    with django_assert_max_num_queries(8):
        assert len(api_client.get(LIST_URL).json()["results"]) == 5


@pytest.mark.django_db
def test_presentation_speaker_search_ignores_removed_speakers(api_client, scheduled):
    removed = UserExt.objects.create_user(username="removed", nickname_ko="지운사람", nickname_en="Removed")
    baker.make(PresentationSpeaker, presentation=scheduled, user=removed).delete()

    response = api_client.get(LIST_URL, {"speaker": "지운"})

    assert response.json()["results"] == []
