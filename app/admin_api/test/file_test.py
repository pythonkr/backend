import uuid
from collections.abc import Iterator

import pytest
from cms.models import Page, Section
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.urls import reverse
from event.models import Event
from event.presentation.models import Presentation
from event.sponsor.models import Sponsor
from file.models import PublicFile
from model_bakery import baker
from participant_portal_api.models import ModificationAudit
from shop.product.models import Product


@pytest.mark.django_db
def test_public_file_list_searches_file_name(api_client):
    logo = PublicFile.objects.create(
        file=ContentFile(b"a", name="sponsor-logo.png"), mimetype="image/png", hash="a", size=1
    )
    PublicFile.objects.create(file=ContentFile(b"b", name="speaker.jpg"), mimetype="image/jpeg", hash="b", size=1)

    response = api_client.get(reverse("v1:admin-public-file-list"), {"name": "LOGO"})

    assert [row["id"] for row in response.json()["results"]] == [str(logo.id)]


@pytest.fixture
def stored_file(db) -> Iterator[PublicFile]:
    # 저장소는 실행 사이에 남으므로 이름을 매번 새로 지어야 이름이 겹쳐 접미사가 붙지 않는다.
    file = PublicFile.objects.create(
        file=ContentFile(b"a", name=f"to-delete-{uuid.uuid4().hex}.png"), mimetype="image/png", hash="a", size=1
    )
    yield file
    file.file.storage.delete(file.file.name)


def _delete(api_client, file: PublicFile):
    return api_client.delete(reverse("v1:admin-public-file-detail", kwargs={"pk": file.pk}))


@pytest.mark.django_db
def test_unused_file_is_removed_from_storage_and_name_can_be_reused(
    api_client, stored_file, django_capture_on_commit_callbacks
):
    storage, name = stored_file.file.storage, stored_file.file.name
    assert storage.exists(name)

    with django_capture_on_commit_callbacks(execute=True):
        assert _delete(api_client, stored_file).status_code == 204

    assert not storage.exists(name)
    assert not PublicFile.objects.filter(pk=stored_file.pk).exists()
    again = PublicFile.objects.create(
        file=ContentFile(b"b", name=name.removeprefix("public/")), mimetype="image/png", hash="b", size=1
    )
    assert again.file.name == name


@pytest.mark.django_db
def test_file_in_use_is_kept_and_usage_is_listed(api_client, stored_file):
    baker.make(Event, logo=stored_file)
    baker.make(Sponsor, logo=stored_file)  # logo·logo_ko 가 같은 파일이어도 후원사 1건

    response = _delete(api_client, stored_file)

    assert response.status_code == 400
    assert "행사 1건" in response.json()["errors"][0]["detail"]
    assert "후원사 1건" in response.json()["errors"][0]["detail"]
    assert PublicFile.objects.filter_active().filter(pk=stored_file.pk).exists()


@pytest.mark.django_db
def test_file_referenced_by_pending_edit_or_page_body_is_kept(api_client, superuser, stored_file):
    presentation = baker.make(Presentation)
    ModificationAudit.objects.create(
        instance_type=ContentType.objects.get_for_model(Presentation),
        instance_id=str(presentation.pk),
        original_data={},
        modification_data={"presentation": {"image": str(stored_file.pk)}},
    )
    page = Page.objects.create(title="t", subtitle="s")
    Section.objects.create(page=page, body_ko=f"![logo](https://media.pycon.kr/{stored_file.file.name})", body_en="")

    detail = _delete(api_client, stored_file).json()["errors"][0]["detail"]

    assert "승인 전 수정 요청 1건" in detail and "페이지 섹션 본문 1건" in detail


@pytest.mark.django_db
def test_file_only_referenced_by_deleted_data_is_hidden_but_kept_in_storage(
    api_client, stored_file, django_capture_on_commit_callbacks
):
    baker.make(Product, image=stored_file).delete()

    with django_capture_on_commit_callbacks(execute=True):
        assert _delete(api_client, stored_file).status_code == 204

    stored_file.refresh_from_db()
    assert stored_file.deleted_at is not None
    assert stored_file.file.storage.exists(stored_file.file.name)
