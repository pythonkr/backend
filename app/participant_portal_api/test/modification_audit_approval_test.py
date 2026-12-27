from contextlib import contextmanager
from types import SimpleNamespace

from core.util.django_orm import model_to_identifier
from core.util.testutil import assert_matches_openapi
from core.util.thread_local import thread_local
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import override
from event.presentation.models import Presentation, PresentationSpeaker
from model_bakery import baker
from participant_portal_api.models import ModificationAudit
from participant_portal_api.serializers.presentation import PresentationPortalSerializer
from participant_portal_api.serializers.user import UserPortalSerializer
from rest_framework import status
from rest_framework.test import APIClient
from user.models import UserExt

ADMIN_URL = "/v1/admin-api/participant_portal_api/modificationaudit/"
APPROVE_URL = ADMIN_URL + "{audit_id}/approve/"
PORTAL_URL = "/v1/participant-portal/modification-audit/"


@contextmanager
def _acting_as(user: UserExt):
    thread_local.current_request = SimpleNamespace(user=user)
    try:
        yield
    finally:
        if hasattr(thread_local, "current_request"):
            del thread_local.current_request


def _request_profile_modification(requester: UserExt, payload: dict, language: str) -> ModificationAudit:
    return _request_modification(UserPortalSerializer, requester, requester, payload, language)


def _request_modification(serializer_class, instance, requester, payload: dict, language: str) -> ModificationAudit:
    with override(language), _acting_as(requester):
        serializer = serializer_class(instance=instance, data=payload, partial=True)
        assert serializer.is_valid(), serializer.errors
        serializer.save()

    return ModificationAudit.objects.get(status=ModificationAudit.Status.REQUESTED)


def test_approve_en_nickname_request_under_ko_locale_keeps_ko_nickname(requester, admin_client):
    audit = _request_profile_modification(requester, {"nickname_en": "NewEnglish"}, language="en")

    response = admin_client.patch(
        APPROVE_URL.format(audit_id=audit.id), data={}, format="json", HTTP_ACCEPT_LANGUAGE="ko"
    )

    assert response.status_code == status.HTTP_200_OK, response.data
    requester.refresh_from_db()
    assert requester.nickname_en == "NewEnglish"
    assert requester.nickname_ko == "한글이름"


def test_approve_ko_nickname_request_under_en_locale_keeps_en_nickname(requester, admin_client):
    audit = _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")

    response = admin_client.patch(
        APPROVE_URL.format(audit_id=audit.id), data={}, format="json", HTTP_ACCEPT_LANGUAGE="en"
    )

    assert response.status_code == status.HTTP_200_OK, response.data
    requester.refresh_from_db()
    assert requester.nickname_ko == "새한글이름"
    assert requester.nickname_en == "EnglishName"


def test_approve_presentation_audit_with_reordered_speakers(db, admin_client):
    """발표자 순서만 뒤집힌 채 저장된 과거 수정 요청도 승인할 수 있어야 한다."""
    presentation = baker.make(Presentation)
    speakers = baker.make(PresentationSpeaker, presentation=presentation, biography_ko="이전 소개", _quantity=2)
    audit = ModificationAudit.objects.create(
        instance_type=ContentType.objects.get_for_model(Presentation),
        instance_id=str(presentation.pk),
        original_data={model_to_identifier(presentation): {}},
        modification_data={
            model_to_identifier(presentation): {
                "speakers": [model_to_identifier(speaker) for speaker in reversed(speakers)]
            },
            model_to_identifier(speakers[0]): {"biography_ko": "새 소개"},
        },
    )

    response = admin_client.patch(APPROVE_URL.format(audit_id=audit.id), data={}, format="json")

    assert response.status_code == status.HTTP_200_OK, response.data
    speakers[0].refresh_from_db()
    assert speakers[0].biography_ko == "새 소개"
    assert set(presentation.speakers.values_list("id", flat=True)) == {speaker.pk for speaker in speakers}


def test_admin_responses_include_requester(requester, superuser, admin_client):
    audit = _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")

    [listed] = admin_client.get(ADMIN_URL).json()["results"]
    previewed = admin_client.get(f"{ADMIN_URL}{audit.id}/preview/").json()["modification_audit"]
    with _acting_as(superuser):
        approved = admin_client.patch(APPROVE_URL.format(audit_id=audit.id), data={}, format="json").json()

    for body in (listed, previewed, approved):
        assert requester.email in body["created_by"]
    assert requester.email in listed["updated_by"]
    assert superuser.email in approved["updated_by"]
    assert "새한글이름" in approved["created_by"]


def test_admin_user_preview_includes_username(requester, admin_client):
    audit = _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")

    body = admin_client.get(f"{ADMIN_URL}{audit.id}/preview/").json()

    assert body["original"]["username"] == body["modified"]["username"] == requester.username


def _assert_previews_match_openapi(audit: ModificationAudit, requester: UserExt, admin_client: APIClient) -> None:
    portal_client = APIClient()
    portal_client.force_authenticate(user=requester)

    for client, base_url in ((admin_client, ADMIN_URL), (portal_client, PORTAL_URL)):
        response = client.get(f"{base_url}{audit.id}/preview/")
        assert response.status_code == status.HTTP_200_OK, response.data
        assert_matches_openapi(response, base_url + "{id}/preview/")


def test_user_preview_matches_openapi_even_without_nickname(requester, admin_client):
    requester.nickname_ko = requester.nickname_en = None
    requester.save()
    audit = _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")

    _assert_previews_match_openapi(audit, requester, admin_client)


def test_presentation_preview_matches_openapi(requester, admin_client):
    presentation = baker.make(Presentation, title_ko="이전 제목")
    baker.make(PresentationSpeaker, presentation=presentation, user=requester)
    audit = _request_modification(
        PresentationPortalSerializer, presentation, requester, {"title_ko": "새 제목"}, language="ko"
    )

    _assert_previews_match_openapi(audit, requester, admin_client)


def test_admin_audit_list_shows_requester_and_filters_by_type(admin_client, requester):
    _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")

    [row] = admin_client.get(ADMIN_URL, {"instance_type": "userext"}).json()["results"]

    assert row["requester_id"] == requester.id
    assert admin_client.get(ADMIN_URL, {"instance_type": "presentation"}).json()["results"] == []
    assert admin_client.get(ADMIN_URL, {"instance_type": "unknown"}).status_code == status.HTTP_400_BAD_REQUEST


def test_admin_audit_list_resolves_merged_requesters_without_extra_queries(
    admin_client, requester, django_assert_max_num_queries
):
    _request_profile_modification(requester, {"nickname_ko": "새한글이름"}, language="ko")
    with django_assert_max_num_queries(20) as captured:
        admin_client.get(ADMIN_URL)
    baseline = len(captured)

    merged_into = baker.make(UserExt, username="merged-into")
    UserExt.objects.filter(pk=requester.pk).update(merged_to=merged_into)
    with django_assert_max_num_queries(baseline) as captured:
        [row] = admin_client.get(ADMIN_URL).json()["results"]

    assert row["requester_id"] == merged_into.id
