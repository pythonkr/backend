import pytest
from django.urls import reverse
from django.utils import timezone
from event.presentation.models import CallForPresentationSchedule, Presentation, PresentationSpeaker
from event.presentation.test.conftest import PresentationTestEntity
from file.models import PublicFile
from model_bakery import baker
from pytest_django import DjangoAssertNumQueries
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_list_query_count_does_not_grow_with_presentations(
    api_client: APIClient,
    create_presentation_set: PresentationTestEntity,
    django_assert_max_num_queries: DjangoAssertNumQueries,
):
    presentation_type = create_presentation_set.presentation_type
    for i in range(3):
        file = PublicFile.objects.create(file=f"public/{i}.pdf", hash=str(i), size=1)
        presentation = baker.make(Presentation, type=presentation_type, public_slideshow_file=file)
        baker.make(PresentationSpeaker, presentation=presentation, user=create_presentation_set.user)
        baker.make(CallForPresentationSchedule, presentation_type=presentation_type, presentation=presentation)

    with django_assert_max_num_queries(6):
        response = api_client.get(reverse("v1:presentation-list"))

    assert len(response.json()) == 4


@pytest.mark.django_db
def test_deleted_call_for_presentation_schedule_is_excluded(
    api_client: APIClient, create_presentation_set: PresentationTestEntity
):
    presentation = create_presentation_set.presentation
    active, _ = (
        baker.make(
            CallForPresentationSchedule,
            presentation_type=create_presentation_set.presentation_type,
            presentation=presentation,
            deleted_at=deleted_at,
        )
        for deleted_at in (None, timezone.now())
    )

    body = api_client.get(reverse("v1:presentation-detail", kwargs={"pk": presentation.id})).json()

    assert [schedule["id"] for schedule in body["call_for_presentation_schedules"]] == [str(active.id)]
