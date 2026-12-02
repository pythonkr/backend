import logging
import uuid
from unittest.mock import Mock, patch

import pytest
from constance.test import override_config
from core.authz.route_toggle import RouteDisabled, RouteToggle
from django.urls import reverse
from opentelemetry.trace import StatusCode
from rest_framework.test import APIClient

_ID = uuid.uuid4()
_OPR = {"order_id": _ID, "order_product_rel_id": _ID}
_ALL_OFF = {toggle: False for toggle in RouteToggle}
_WEBHOOK_URL = reverse("v1:payment_histories-list")
_SCANCODE_URL = reverse("v1:scancode-list")

GATED_ROUTES = [
    (RouteToggle.EVENT_SEASON, "get", reverse("v1:cart-list")),
    (RouteToggle.EVENT_SEASON, "post", reverse("v1:cart-products-list")),
    (RouteToggle.EVENT_SEASON, "delete", reverse("v1:cart-products-detail", kwargs={"order_product_rel_id": _ID})),
    (RouteToggle.EVENT_SEASON, "post", reverse("v1:orders-list")),
    (RouteToggle.EVENT_SEASON, "post", reverse("v1:orders-create-single-product-order")),
    (RouteToggle.EVENT_SEASON, "delete", reverse("v1:orders-detail", kwargs={"order_id": _ID})),
    (RouteToggle.EVENT_SEASON, "patch", reverse("v1:order-products-detail", kwargs=_OPR)),
    (RouteToggle.EVENT_SEASON, "patch", reverse("v1:order-products-modify-options", kwargs=_OPR)),
    (RouteToggle.EVENT_SEASON, "delete", reverse("v1:order-products-detail", kwargs=_OPR)),
    (RouteToggle.EVENT_SEASON, "get", _SCANCODE_URL),
    (RouteToggle.EVENT_SEASON, "get", reverse("v1:registration_desk:orders-list")),
    (RouteToggle.PAYMENT_WEBHOOK, "post", _WEBHOOK_URL),
    (RouteToggle.ORDER_HISTORY, "get", reverse("v1:orders-list")),
    (RouteToggle.ORDER_HISTORY, "get", reverse("v1:orders-detail", kwargs={"order_id": _ID})),
    (RouteToggle.ORDER_HISTORY, "get", reverse("v1:orders-retrieve-receipt", kwargs={"order_id": _ID})),
]

ALWAYS_OPEN_ROUTES = [
    ("post", reverse("v1:order-products-certificate", kwargs=_OPR)),
    ("get", reverse("v1:products-list")),
    ("get", reverse("v1:certificate-verify", kwargs={"token": "x"})),
]


@pytest.fixture
def superuser_client(django_user_model) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=django_user_model.objects.create_superuser(username="su"))
    return client


@pytest.mark.parametrize(("toggle", "method", "url"), GATED_ROUTES)
@pytest.mark.django_db
def test_gated_route_follows_only_its_own_toggle(superuser_client, toggle, method, url):
    with override_config(**{t: False for t in RouteToggle if t is not toggle}):
        assert getattr(superuser_client, method)(url).status_code != 503
    with override_config(**{toggle: False}):
        assert getattr(superuser_client, method)(url).status_code == 503


@pytest.mark.parametrize(("method", "url"), ALWAYS_OPEN_ROUTES)
@pytest.mark.django_db
def test_always_open_route_ignores_toggles(method, url):
    with override_config(**_ALL_OFF):
        assert getattr(APIClient(), method)(url).status_code != 503


@pytest.mark.django_db
def test_json_route_returns_standardized_error():
    with override_config(**_ALL_OFF):
        response = APIClient().post(_WEBHOOK_URL)
    assert response.json() == {
        "type": "server_error",
        "errors": [{"code": "route_disabled", "detail": RouteDisabled.default_detail, "attr": None}],
    }


@pytest.mark.django_db
def test_html_route_renders_503_page():
    with override_config(**_ALL_OFF):
        response = APIClient().get(_SCANCODE_URL)
    assert response.status_code == 503
    assert response["Content-Type"].startswith("text/html")
    assert RouteDisabled.default_detail in response.content.decode()


@pytest.mark.django_db
def test_blocked_request_is_not_reported_as_server_error():
    handler = Mock(level=logging.ERROR)  # django.request 는 propagate=False 라 caplog 로 못 잡음
    logger = logging.getLogger("django.request")
    logger.addHandler(handler)
    try:
        with override_config(**_ALL_OFF), patch("core.exception_handler.trace") as otel_trace:
            APIClient().post(_WEBHOOK_URL)
    finally:
        logger.removeHandler(handler)

    handler.handle.assert_not_called()
    otel_trace.get_current_span.return_value.set_status.assert_called_once_with(StatusCode.OK)


@pytest.mark.django_db
def test_registration_desk_checks_authorization_before_toggle():
    with override_config(**_ALL_OFF):
        assert APIClient().get(reverse("v1:registration_desk:orders-list")).status_code == 403
