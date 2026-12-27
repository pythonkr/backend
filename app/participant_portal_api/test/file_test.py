import unicodedata

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from file.models import PublicFile
from rest_framework import status
from rest_framework.test import APIClient
from user.models import UserExt

LIST_URL = "/v1/participant-portal/public-file/"
UPLOAD_URL = "/v1/participant-portal/public-file/upload/"


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def user(db) -> UserExt:
    return UserExt.objects.create_user(username="participant", email="participant@example.com")


@pytest.fixture
def user_client(user) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client


def _upload(client: APIClient, filename: str):
    return client.post(UPLOAD_URL, {"file": SimpleUploadedFile(filename, b"content")}, format="multipart")


@pytest.mark.parametrize("filename", ["a.jpg", "a.jpeg", "a.png", "a.webp", "a.gif", "a.PNG"])
def test_upload_accepts_images(user_client, user, filename):
    response = _upload(user_client, filename)

    assert response.status_code == status.HTTP_201_CREATED, response.data
    assert PublicFile.objects.get(id=response.data["id"]).created_by == user
    assert [f["id"] for f in user_client.get(LIST_URL).json()] == [response.data["id"]]


@pytest.mark.parametrize("filename", ["a.html", "a.svg", "a.heic", "a.pdf", "a.png.html", "a"])
def test_upload_rejects_other_extensions(user_client, filename):
    response = _upload(user_client, filename)

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
    [error] = response.json()["errors"]
    assert (error["attr"], error["code"]) == ("file", "invalid_extension")
    assert not PublicFile.objects.exists()


def test_upload_stores_decomposed_korean_filename_as_nfc(user_client):
    response = _upload(user_client, unicodedata.normalize("NFD", "2026.08.16_발표자_사진.png"))

    assert response.status_code == status.HTTP_201_CREATED, response.data
    assert PublicFile.objects.get(id=response.data["id"]).file.name == "public/2026.08.16_발표자_사진.png"


def test_upload_rejects_filename_that_cannot_be_shortened(user_client):
    response = _upload(user_client, f"2026.08.16_{'가' * 100}.png")

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
    [error] = response.json()["errors"]
    assert (error["attr"], error["code"]) == ("file", "invalid_filename")


@pytest.mark.django_db
def test_anonymous_upload_is_rejected():
    assert _upload(APIClient(), "a.png").status_code == status.HTTP_403_FORBIDDEN
    assert not PublicFile.objects.exists()
