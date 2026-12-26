import pytest
from admin_api.models import RuntimeSettingChange
from constance import config
from django.conf import settings
from django.urls import reverse
from rest_framework.test import APIClient

LIST_URL = reverse("v1:admin-constance-config-list")
DETAIL_URL = reverse("v1:admin-constance-config-detail", kwargs={"key": "PAYMENT_WEBHOOK_ENABLED"})


@pytest.mark.django_db
def test_list_returns_every_constance_key(api_client):
    response = api_client.get(LIST_URL)
    assert response.status_code == 200
    assert {item["key"] for item in response.json()} == set(settings.CONSTANCE_CONFIG)
    assert {
        "key": "PAYMENT_WEBHOOK_ENABLED",
        "value": True,
        "default": True,
        "help_text": settings.CONSTANCE_CONFIG["PAYMENT_WEBHOOK_ENABLED"][1],
        "last_changed_at": None,
        "last_changed_by": None,
    } in response.json()


@pytest.mark.django_db
def test_partial_update_changes_value(api_client):
    response = api_client.patch(DETAIL_URL, data={"value": False}, format="json")
    assert response.status_code == 200
    assert response.json()["value"] is False
    assert config.PAYMENT_WEBHOOK_ENABLED is False


@pytest.mark.parametrize("payload", [{"value": "false"}, {"value": 0}, {"value": None}, {}])
@pytest.mark.django_db
def test_partial_update_rejects_wrong_type(api_client, payload):
    response = api_client.patch(DETAIL_URL, data=payload, format="json")
    assert response.status_code == 400
    assert config.PAYMENT_WEBHOOK_ENABLED is True


@pytest.mark.django_db
def test_partial_update_unknown_key_returns_404(api_client):
    url = reverse("v1:admin-constance-config-detail", kwargs={"key": "UNKNOWN_KEY"})
    assert api_client.patch(url, data={"value": True}, format="json").status_code == 404


@pytest.mark.django_db
def test_non_superuser_is_forbidden(customer_user):
    client = APIClient()
    client.force_authenticate(user=customer_user)
    assert client.get(LIST_URL).status_code == 403
    assert client.patch(DETAIL_URL, data={"value": False}, format="json").status_code == 403
    assert config.PAYMENT_WEBHOOK_ENABLED is True


@pytest.mark.django_db
def test_change_is_recorded_and_list_shows_last_change(api_client, superuser):
    def webhook_item() -> dict:
        return next(item for item in api_client.get(LIST_URL).json() if item["key"] == "PAYMENT_WEBHOOK_ENABLED")

    assert (webhook_item()["last_changed_at"], webhook_item()["last_changed_by"]) == (None, None)

    api_client.patch(DETAIL_URL, data={"value": False}, format="json")
    api_client.patch(DETAIL_URL, data={"value": True}, format="json")

    [latest, first] = RuntimeSettingChange.objects.filter(key="PAYMENT_WEBHOOK_ENABLED").order_by("-created_at")
    assert (first.before, first.after, latest.before, latest.after) == (True, False, False, True)
    assert webhook_item()["last_changed_by"] == str(superuser)
    assert webhook_item()["last_changed_at"] is not None


@pytest.mark.django_db
def test_rejected_change_is_not_recorded(api_client):
    api_client.patch(DETAIL_URL, data={"value": "false"}, format="json")

    assert not RuntimeSettingChange.objects.exists()
