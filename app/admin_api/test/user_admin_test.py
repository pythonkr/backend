import http

import pytest
from allauth.account.models import EmailAddress
from django.urls import reverse
from user.models import UserExt
from user.models.mcp_token import McpToken


@pytest.fixture
def inactive_user(db) -> UserExt:
    return UserExt.objects.create_user(username="sleeping", email="sleeping@example.com", is_active=False)


def _usernames(response) -> set[str]:
    body = response.json()
    return {row["username"] for row in body.get("results", body)}


@pytest.mark.django_db
def test_user_list_includes_inactive_users_and_filters_by_state(api_client, inactive_user):
    url = reverse("v1:admin-user-list")

    assert inactive_user.username in _usernames(api_client.get(url))
    assert _usernames(api_client.get(url, {"is_active": "false"})) == {inactive_user.username}
    assert inactive_user.username not in _usernames(api_client.get(url, {"is_active": "true"}))


@pytest.mark.django_db
def test_inactive_user_can_be_reactivated(api_client, inactive_user):
    response = api_client.patch(
        reverse("v1:admin-user-detail", kwargs={"pk": inactive_user.pk}), {"is_active": True}, format="json"
    )

    assert response.status_code == http.HTTPStatus.OK, response.json()
    inactive_user.refresh_from_db()
    assert inactive_user.is_active


@pytest.mark.django_db
def test_user_selectables_offer_only_active_users(api_client, inactive_user):
    response = api_client.get(reverse("v1:admin-user-response-selectables"))

    assert response.status_code == http.HTTPStatus.OK
    assert str(inactive_user.pk) not in {choice["const"] for choice in response.json()["results"]}


@pytest.mark.django_db
@pytest.mark.parametrize(("value", "expected"), [("+82 10-1234-5678", "01012345678"), ("", None)])
def test_admin_can_store_own_phone_for_test_sends(api_client, superuser, value, expected):
    response = api_client.patch(
        reverse("v1:admin-user-detail", kwargs={"pk": superuser.pk}), {"phone": value}, format="json"
    )

    assert response.status_code == http.HTTPStatus.OK, response.json()
    assert UserExt.objects.get(pk=superuser.pk).phone == expected


@pytest.mark.django_db
@pytest.mark.parametrize("value", ["+886912345678", "1234"])
def test_admin_phone_rejects_foreign_or_invalid_numbers(api_client, superuser, value):
    response = api_client.patch(
        reverse("v1:admin-user-detail", kwargs={"pk": superuser.pk}), {"phone": value}, format="json"
    )

    assert response.status_code == http.HTTPStatus.BAD_REQUEST


@pytest.mark.django_db
def test_mcp_token_carries_purpose_name_and_can_be_renamed(api_client, superuser):
    issued = api_client.post(
        reverse("v1:admin-user-issue-mcp-token", kwargs={"pk": superuser.pk}), {"name": "노트북 Claude"}, format="json"
    )
    assert issued.status_code == http.HTTPStatus.CREATED

    token = McpToken.objects.get(user=superuser)
    assert str(token) == f"노트북 Claude ({superuser.username})"
    url = reverse("v1:admin-mcp-token-detail", kwargs={"pk": token.pk})
    renamed = api_client.patch(url, {"name": "사무실 PC", "last_used_at": "2020-01-01T00:00:00Z"}, format="json")

    assert (renamed.json()["name"], renamed.json()["last_used_at"]) == ("사무실 PC", None)


@pytest.mark.django_db
def test_mcp_token_without_name_still_reads_as_a_token(api_client, superuser):
    api_client.post(reverse("v1:admin-user-issue-mcp-token", kwargs={"pk": superuser.pk}))

    token = McpToken.objects.get(user=superuser)
    assert str(token) == f"이름 없는 토큰 {str(token.id)[:8]} ({superuser.username})"


@pytest.mark.django_db
def test_admin_user_email_filter_finds_secondary_addresses(api_client):
    owner = UserExt.objects.create_user(username="owner", email="main@example.com", password="x")  # nosec: B106
    EmailAddress.objects.create(user=owner, email="alt@example.com", verified=True)
    UserExt.objects.create_user(username="other", email="other@example.com", password="x")  # nosec: B106

    rows = api_client.get(reverse("v1:admin-user-list"), {"email": "alt@"}).json()["results"]

    assert [r["username"] for r in rows] == ["owner"]


@pytest.mark.django_db
def test_admin_phone_accepts_domestic_landline(api_client, superuser):
    response = api_client.patch(
        reverse("v1:admin-user-detail", kwargs={"pk": superuser.pk}), {"phone": "02-123-4567"}, format="json"
    )

    assert (response.status_code, response.json()["phone"]) == (http.HTTPStatus.OK, "021234567")
