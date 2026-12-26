import http

import pytest
from django.urls import reverse
from user.models import UserExt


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
def test_admin_phone_rejects_foreign_or_invalid_numbers(api_client, superuser):
    for value in ("+886912345678", "1234"):
        response = api_client.patch(
            reverse("v1:admin-user-detail", kwargs={"pk": superuser.pk}), {"phone": value}, format="json"
        )
        assert response.status_code == http.HTTPStatus.BAD_REQUEST
