import http
from unittest.mock import patch

import pytest
from core.util.google_api import fetch_token_email
from django.urls import reverse
from external_api.google_oauth2.models import GoogleOAuth2
from httpx import HTTPError
from rest_framework.test import APIClient

SERIALIZER_PATH = "admin_api.serializers.external_api.google_oauth2"


@pytest.fixture(autouse=True)
def no_gmail_profile_lookup():
    # 이메일을 못 받으면 Gmail 프로필을 부르므로 막는다.
    with patch(f"{SERIALIZER_PATH}.fetch_gmail_address", return_value=None) as mock:
        yield mock


@pytest.fixture
def google_oauth_record(db):
    return GoogleOAuth2.objects.create(refresh_token="rt-test")  # nosec: B106


# ---- Auth -------------------------------------------------------------------


@pytest.mark.django_db
def test_unauthenticated_request_is_rejected():
    response = APIClient().get(reverse("v1:admin-google-oauth2-list"))
    assert response.status_code in (http.HTTPStatus.FORBIDDEN, http.HTTPStatus.UNAUTHORIZED)


# ---- CRUD -------------------------------------------------------------------


@pytest.mark.django_db
def test_list_returns_active_records(api_client, google_oauth_record):
    response = api_client.get(reverse("v1:admin-google-oauth2-list"))
    assert response.status_code == http.HTTPStatus.OK
    ids = [row["id"] for row in response.json()["results"]]
    assert str(google_oauth_record.id) in ids


@pytest.mark.django_db
def test_list_excludes_soft_deleted(api_client, google_oauth_record):
    GoogleOAuth2.objects.filter(id=google_oauth_record.id).delete()
    response = api_client.get(reverse("v1:admin-google-oauth2-list"))
    assert response.status_code == http.HTTPStatus.OK
    assert response.json()["results"] == []


@pytest.mark.django_db
def test_retrieve_includes_refresh_token(api_client, google_oauth_record):
    response = api_client.get(reverse("v1:admin-google-oauth2-detail", kwargs={"pk": google_oauth_record.id}))
    assert response.status_code == http.HTTPStatus.OK
    assert response.json()["refresh_token"] == google_oauth_record.refresh_token


@pytest.mark.django_db
def test_create_with_refresh_token(api_client):
    with (
        patch(f"{SERIALIZER_PATH}.fetch_access_token", return_value={"access_token": "tok"}),
        patch(f"{SERIALIZER_PATH}.fetch_token_email", return_value="mail@pycon.kr") as mock_email,
    ):
        response = api_client.post(
            reverse("v1:admin-google-oauth2-list"),
            data={"refresh_token": "rt-new"},
            format="json",
        )
    assert response.status_code == http.HTTPStatus.CREATED
    assert (response.json()["email"], response.json()["str_repr"]) == ("mail@pycon.kr", "mail@pycon.kr")
    assert GoogleOAuth2.objects.get(refresh_token="rt-new").email == "mail@pycon.kr"  # nosec: B106
    mock_email.assert_called_once_with("tok")


@pytest.mark.django_db
def test_create_rejects_invalid_refresh_token(api_client):
    with patch(f"{SERIALIZER_PATH}.fetch_access_token", side_effect=HTTPError("invalid_grant")):
        response = api_client.post(
            reverse("v1:admin-google-oauth2-list"),
            data={"refresh_token": "rt-bad"},
            format="json",
        )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    assert not GoogleOAuth2.objects.filter(refresh_token="rt-bad").exists()  # nosec: B106


@pytest.mark.django_db
def test_partial_update_changes_refresh_token(api_client, google_oauth_record):
    with (
        patch(f"{SERIALIZER_PATH}.fetch_access_token", return_value={"access_token": "tok"}),
        patch(f"{SERIALIZER_PATH}.fetch_token_email", return_value=None),
    ):
        response = api_client.patch(
            reverse("v1:admin-google-oauth2-detail", kwargs={"pk": google_oauth_record.id}),
            data={"refresh_token": "rt-updated"},
            format="json",
        )
    assert response.status_code == http.HTTPStatus.OK
    google_oauth_record.refresh_from_db()
    assert google_oauth_record.refresh_token == "rt-updated"  # nosec: B105


@pytest.mark.django_db
def test_partial_update_skips_validation_when_refresh_token_unchanged(api_client, google_oauth_record):
    with patch(f"{SERIALIZER_PATH}.fetch_access_token") as mock_fetch:
        response = api_client.patch(
            reverse("v1:admin-google-oauth2-detail", kwargs={"pk": google_oauth_record.id}),
            data={"refresh_token": google_oauth_record.refresh_token},
            format="json",
        )
    assert response.status_code == http.HTTPStatus.OK
    mock_fetch.assert_not_called()


@pytest.mark.django_db
def test_destroy_soft_deletes(api_client, google_oauth_record):
    response = api_client.delete(reverse("v1:admin-google-oauth2-detail", kwargs={"pk": google_oauth_record.id}))
    assert response.status_code == http.HTTPStatus.NO_CONTENT
    google_oauth_record.refresh_from_db()
    assert google_oauth_record.deleted_at is not None


@pytest.mark.django_db
def test_put_is_405(api_client, google_oauth_record):
    response = api_client.put(
        reverse("v1:admin-google-oauth2-detail", kwargs={"pk": google_oauth_record.id}),
        data={"refresh_token": "rt-x"},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.METHOD_NOT_ALLOWED


# ---- access-token action ----------------------------------------------------


@pytest.mark.django_db
def test_access_token_returns_full_info_on_success(api_client, google_oauth_record):
    with (
        patch(
            f"{SERIALIZER_PATH}.fetch_access_token",
            return_value={
                "access_token": "ya29.x",
                "token_type": "Bearer",
                "expires_in": 3599,
                "scope": "https://x https://y",
            },
        ),
        patch(
            f"{SERIALIZER_PATH}.fetch_token_info",
            return_value={
                "expires_in": "3500",
                "email": "foo@bar",
                "aud": "client-id",
                "scope": "https://x https://y",
            },
        ),
    ):
        response = api_client.post(
            reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id})
        )
    assert response.status_code == http.HTTPStatus.OK
    body = response.json()
    assert body == {
        "is_valid": True,
        "access_token": "ya29.x",
        "token_type": "Bearer",
        "expires_in": 3500,
        "scopes": ["https://x", "https://y"],
        "email": "foo@bar",
        "audience": "client-id",
        "error": None,
    }


@pytest.mark.django_db
def test_access_token_falls_back_to_token_payload_when_tokeninfo_fails(api_client, google_oauth_record):
    with (
        patch(
            f"{SERIALIZER_PATH}.fetch_access_token",
            return_value={
                "access_token": "ya29.x",
                "token_type": "Bearer",
                "expires_in": 3599,
                "scope": "https://x",
            },
        ),
        patch(f"{SERIALIZER_PATH}.fetch_token_info", side_effect=HTTPError("boom")),
    ):
        response = api_client.post(
            reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id})
        )
    assert response.status_code == http.HTTPStatus.OK
    body = response.json()
    assert body["is_valid"] is True
    assert body["access_token"] == "ya29.x"
    assert body["expires_in"] == 3599
    assert body["scopes"] == ["https://x"]
    assert body["email"] is None
    assert body["audience"] is None


@pytest.mark.django_db
def test_access_token_returns_502_when_refresh_fails(api_client, google_oauth_record):
    with patch(f"{SERIALIZER_PATH}.fetch_access_token", side_effect=HTTPError("invalid_grant")):
        response = api_client.post(
            reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id})
        )
    assert response.status_code == http.HTTPStatus.BAD_GATEWAY
    assert "invalid_grant" in response.json()["detail"]


@pytest.mark.django_db
def test_access_token_calls_google_with_record_refresh_token(api_client, google_oauth_record):
    with (
        patch(
            f"{SERIALIZER_PATH}.fetch_access_token",
            return_value={"access_token": "tok", "scope": ""},
        ) as mock_fetch,
        patch(f"{SERIALIZER_PATH}.fetch_token_info", return_value={}),
    ):
        api_client.post(reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id}))
    mock_fetch.assert_called_once_with(google_oauth_record.refresh_token)


@pytest.mark.django_db
def test_access_token_fills_missing_email_for_older_records(api_client, google_oauth_record):
    assert str(google_oauth_record) == "Google 계정 (이메일 확인 전)"
    with (
        patch(f"{SERIALIZER_PATH}.fetch_access_token", return_value={"access_token": "ya29.x"}),
        patch(f"{SERIALIZER_PATH}.fetch_token_info", return_value={"email": "mail@pycon.kr"}),
    ):
        api_client.post(reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id}))

    google_oauth_record.refresh_from_db()
    assert str(google_oauth_record) == "mail@pycon.kr"


def test_fetch_token_email_returns_none_when_google_fails():
    with (
        patch("core.util.google_api.fetch_token_info", side_effect=HTTPError("boom")),
        patch("core.util.google_api.httpx_get", side_effect=HTTPError("boom")),
    ):
        assert fetch_token_email("tok") is None


@pytest.mark.django_db
def test_oauth_redirect_stores_account_email(client):
    session = client.session
    session["google_oauth2_state"] = "st"
    session.save()
    credentials = type("Credentials", (), {"refresh_token": "rt-cb", "token": "at-cb"})()
    with (
        patch("external_api.google_oauth2.views.create_oauth_flow"),
        patch("external_api.google_oauth2.views.fetch_credentials", return_value=credentials),
        patch("external_api.google_oauth2.views.fetch_token_email", return_value="mail@pycon.kr") as mock_email,
    ):
        response = client.get(reverse("v1:google-oauth2-redirect"), {"code": "c", "state": "st"})

    assert response.status_code == http.HTTPStatus.OK, response.content
    assert GoogleOAuth2.objects.get(refresh_token="rt-cb").email == "mail@pycon.kr"  # nosec: B106
    mock_email.assert_called_once_with("at-cb")


def test_fetch_token_email_falls_back_to_gmail_profile_without_email_scope():
    profile = type(
        "R", (), {"raise_for_status": lambda self: self, "json": lambda self: {"emailAddress": "mail@pycon.kr"}}
    )()
    with (
        patch("core.util.google_api.fetch_token_info", return_value={"scope": "https://mail.google.com/"}),
        patch("core.util.google_api.httpx_get", return_value=profile) as mock_get,
    ):
        assert fetch_token_email("tok") == "mail@pycon.kr"
    assert mock_get.call_args.kwargs["headers"] == {"Authorization": "Bearer tok"}


@pytest.mark.django_db
def test_access_token_reads_email_from_gmail_when_tokeninfo_has_none(
    api_client, google_oauth_record, no_gmail_profile_lookup
):
    no_gmail_profile_lookup.return_value = "mail@pycon.kr"
    with (
        patch(f"{SERIALIZER_PATH}.fetch_access_token", return_value={"access_token": "ya29.x"}),
        patch(f"{SERIALIZER_PATH}.fetch_token_info", return_value={}),
    ):
        api_client.post(reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": google_oauth_record.id}))

    google_oauth_record.refresh_from_db()
    assert google_oauth_record.email == "mail@pycon.kr"
    no_gmail_profile_lookup.assert_called_once_with("ya29.x")


@pytest.mark.django_db
def test_access_token_skips_gmail_when_email_is_already_stored(api_client, no_gmail_profile_lookup):
    record = GoogleOAuth2.objects.create(refresh_token="rt-known", email="mail@pycon.kr")  # nosec: B106
    with (
        patch(f"{SERIALIZER_PATH}.fetch_access_token", return_value={"access_token": "ya29.x"}),
        patch(f"{SERIALIZER_PATH}.fetch_token_info", return_value={}),
    ):
        body = api_client.post(reverse("v1:admin-google-oauth2-issue-access-token", kwargs={"pk": record.id})).json()

    assert body["email"] == "mail@pycon.kr"
    no_gmail_profile_lookup.assert_not_called()
