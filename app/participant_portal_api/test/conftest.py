import pytest
from rest_framework.test import APIClient
from user.models import UserExt


@pytest.fixture
def requester(db) -> UserExt:
    return UserExt.objects.create_user(
        username="requester", email="requester@example.com", nickname_ko="한글이름", nickname_en="EnglishName"
    )


@pytest.fixture
def superuser(db) -> UserExt:
    return UserExt.objects.create_superuser(username="admin", email="admin@example.com")


@pytest.fixture
def admin_client(superuser) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=superuser)
    return client
