import pytest
from django.core.files.base import ContentFile
from django.urls import reverse
from file.models import PublicFile


@pytest.mark.django_db
def test_public_file_list_searches_file_name(api_client):
    logo = PublicFile.objects.create(
        file=ContentFile(b"a", name="sponsor-logo.png"), mimetype="image/png", hash="a", size=1
    )
    PublicFile.objects.create(file=ContentFile(b"b", name="speaker.jpg"), mimetype="image/jpeg", hash="b", size=1)

    response = api_client.get(reverse("v1:admin-public-file-list"), {"name": "LOGO"})

    assert [row["id"] for row in response.json()["results"]] == [str(logo.id)]
