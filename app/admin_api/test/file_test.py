import errno
import unicodedata
from unittest.mock import patch

import pytest
from cms.models import Page, Section
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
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


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def stored_file(db) -> PublicFile:
    return PublicFile.objects.create(
        file=ContentFile(b"a", name="to-delete.png"), mimetype="image/png", hash="a", size=1
    )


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

    assert "승인 전 수정 요청 1건" in detail and "페이지 섹션 본문에 붙인 주소 1건" in detail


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


@pytest.mark.django_db
def test_file_whose_encoded_url_is_in_other_markdown_is_kept(api_client):
    korean = PublicFile.objects.create(
        file=ContentFile(b"a", name="행사 사진.png"), mimetype="image/png", hash="a", size=1
    )
    baker.make(Sponsor, description_ko=f"![]({korean.file.url})")

    detail = _delete(api_client, korean).json()["errors"][0]["detail"]

    assert "후원사 본문에 붙인 주소 1건" in detail


@pytest.mark.django_db
def test_public_file_list_orders_by_size_both_ways(api_client):
    small = PublicFile.objects.create(file=ContentFile(b"a", name="small.png"), mimetype="image/png", hash="a", size=1)
    big = PublicFile.objects.create(file=ContentFile(b"b", name="big.png"), mimetype="image/png", hash="b", size=9)
    url = reverse("v1:admin-public-file-list")

    for ordering, expected in (("size", [small, big]), ("-size", [big, small])):
        rows = api_client.get(url, {"ordering": ordering}).json()["results"]
        assert [row["id"] for row in rows] == [str(f.id) for f in expected]
    assert api_client.get(url, {"ordering": "no_such_field"}).status_code == 200


def _upload(api_client, filename: str, content: bytes = b"content"):
    return api_client.post(
        reverse("v1:admin-public-file-upload"), {"file": SimpleUploadedFile(filename, content)}, format="multipart"
    )


@pytest.mark.django_db
def test_upload_stores_decomposed_korean_filename_as_nfc(api_client):
    name = "2026.08.16_파이콘_한국_2026_-_사내_Python_Package_Registry_구축기_feat._AWS_CodeArtifact.pdf"

    response = _upload(api_client, unicodedata.normalize("NFD", name))

    assert response.status_code == 201, response.data
    assert PublicFile.objects.get(id=response.data["id"]).file.name == f"public/{name}"


@pytest.mark.django_db
@pytest.mark.parametrize("root", [f"2026.08.16_{'가' * 100}", "가" * 84, "a" * 200])
def test_upload_shortens_long_filename_keeping_extension(api_client, root):
    # 같은 이름을 다시 올려 스토리지가 접미사를 붙이는 경우까지 확인한다.
    for content in (b"first", b"second"):
        response = _upload(api_client, f"{root}.pdf", content)

        assert response.status_code == 201, response.data
        saved = PublicFile.objects.get(id=response.data["id"]).file.name.removeprefix("public/")
        assert saved.startswith(root[:4]) and saved.endswith(".pdf")
        assert len(saved) <= 93 and len(saved.encode()) <= 255


@pytest.mark.django_db
def test_upload_rejects_filename_whose_extension_is_too_long(api_client):
    response = _upload(api_client, f"a.{'b' * 150}")

    assert response.status_code == 400, response.data
    [error] = response.json()["errors"]
    assert (error["attr"], error["code"]) == ("file", "invalid_filename")


@pytest.mark.django_db
@patch("file.models.PublicFile.save", side_effect=OSError(errno.ENAMETOOLONG, "File name too long"))
def test_upload_rejects_filename_over_filesystem_byte_limit(_save, api_client):
    response = _upload(api_client, f"a.{'가' * 85}")

    assert response.status_code == 400, response.data
    assert response.json()["errors"][0]["code"] == "invalid_filename"
