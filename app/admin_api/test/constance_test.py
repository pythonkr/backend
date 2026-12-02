import pytest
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
