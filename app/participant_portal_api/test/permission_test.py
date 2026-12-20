import uuid

import pytest
from rest_framework import status
from rest_framework.test import APIClient

PORTAL_URL = "/v1/participant-portal/"
ID = uuid.uuid4()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "user/me/"),
        ("patch", "user/me/"),
        ("get", "public-file/"),
        ("post", "public-file/upload/"),
        ("get", "presentation/"),
        ("get", f"presentation/{ID}/"),
        ("patch", f"presentation/{ID}/"),
        ("get", "modification-audit/"),
        ("get", f"modification-audit/{ID}/"),
        ("get", f"modification-audit/{ID}/preview/"),
        ("patch", f"modification-audit/{ID}/cancel/"),
    ],
)
def test_portal_requires_login(method, path):
    response = getattr(APIClient(), method)(PORTAL_URL + path)

    assert response.status_code == status.HTTP_403_FORBIDDEN, response.data


@pytest.mark.django_db
def test_signout_is_allowed_without_login():
    response = APIClient().delete(f"{PORTAL_URL}user/signout/")

    assert response.status_code == status.HTTP_204_NO_CONTENT
