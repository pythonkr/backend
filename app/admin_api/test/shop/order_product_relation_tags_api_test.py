import json
import uuid

import pytest
from admin_api.test.helpers import OrderProductNotificationsAdminApi
from django.urls import reverse
from notification.models import EmailNotificationTemplate
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_400_BAD_REQUEST,
    HTTP_403_FORBIDDEN,
)
from shop.order.models import OrderProductRelationTag

LIST_URL = reverse("v1:admin-shop-order-product-relation-tag-list")


def _assign_url(tag_id, action: str = "assign") -> str:
    return reverse(f"v1:admin-shop-order-product-relation-tag-{action}", args=[tag_id])


@pytest.fixture
def speaker_tag(db) -> OrderProductRelationTag:
    return OrderProductRelationTag.objects.create(code="speaker", name="발표자")


@pytest.mark.parametrize("client_fixture", ["anon_client", "customer_client"])
@pytest.mark.django_db
def test_tag_list_rejects_non_superuser(request, client_fixture):
    assert request.getfixturevalue(client_fixture).get(LIST_URL).status_code == HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_tag_create_and_reject_duplicated_code(api_client):
    create = api_client.post(LIST_URL, {"code": "speaker", "name": "발표자", "priority": 1}, format="json")
    assert create.status_code == HTTP_201_CREATED

    duplicated = api_client.post(LIST_URL, {"code": "speaker", "name": "다른 이름"}, format="json")
    assert duplicated.status_code == HTTP_400_BAD_REQUEST
    assert "code" in str(duplicated.json())


@pytest.mark.django_db
def test_tag_create_allows_code_of_soft_deleted_tag(api_client):
    OrderProductRelationTag.objects.create(code="speaker", name="발표자").delete()

    assert api_client.post(LIST_URL, {"code": "speaker", "name": "발표자"}, format="json").status_code == (
        HTTP_201_CREATED
    )


@pytest.mark.django_db
def test_assign_attaches_tag_to_filtered_order_products(api_client, speaker_tag, order_factory):
    order = order_factory(status="completed")
    order_product = order.products.get()

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?order_id={order.id}")

    assert response.status_code == HTTP_200_OK
    assert response.json() == {"affected": 1, "changed": 1}
    assert list(order_product.tags.all()) == [speaker_tag]


@pytest.mark.django_db
def test_assign_is_idempotent(api_client, speaker_tag, order_factory):
    order = order_factory(status="completed")
    url = f"{_assign_url(speaker_tag.id)}?order_id={order.id}"

    api_client.post(url)
    api_client.post(url)

    assert order.products.get().tags.count() == 1


@pytest.mark.django_db
def test_assign_skips_order_products_outside_the_filter(api_client, speaker_tag, order_factory):
    order_factory(status="completed")
    other_order = order_factory(status="completed")

    api_client.post(f"{_assign_url(speaker_tag.id)}?order_id={other_order.id}")

    assert speaker_tag.order_product_relations.count() == 1


@pytest.mark.django_db
def test_assign_rejects_request_without_any_filter(api_client, speaker_tag, order_factory):
    order_factory(status="completed")

    response = api_client.post(_assign_url(speaker_tag.id))

    assert response.status_code == HTTP_400_BAD_REQUEST
    assert "조회 조건" in str(response.json())
    assert speaker_tag.order_product_relations.count() == 0


@pytest.mark.django_db
def test_unassign_detaches_tag(api_client, speaker_tag, order_factory):
    order = order_factory(status="completed")
    speaker_tag.order_product_relations.add(order.products.get())

    response = api_client.post(f"{_assign_url(speaker_tag.id, 'unassign')}?order_id={order.id}")

    assert response.status_code == HTTP_200_OK
    assert response.json() == {"affected": 1, "changed": 1}
    assert speaker_tag.order_product_relations.count() == 0


@pytest.mark.django_db
def test_order_detail_exposes_tags(api_client, speaker_tag, order_factory):
    order = order_factory(status="completed")
    speaker_tag.order_product_relations.add(order.products.get())

    body = api_client.get(reverse("v1:admin-shop-order-detail", args=[order.id])).json()

    assert body["products"][0]["tags"] == [{"id": str(speaker_tag.id), "code": "speaker", "name": "발표자"}]


@pytest.mark.django_db
def test_assign_rejects_invalid_filter_value(api_client, speaker_tag, order_factory):
    order_factory(status="completed")

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?first_paid_at_after=어제")

    assert response.status_code == HTTP_400_BAD_REQUEST
    assert speaker_tag.order_product_relations.count() == 0


@pytest.mark.django_db
def test_assign_rejects_blank_filter_value(api_client, speaker_tag, order_factory):
    # django-filter 는 빈 값을 무시하므로 `?id=` 가 전체 태깅이 되면 안 된다.
    order_factory(status="completed")

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?id=")

    assert response.status_code == HTTP_400_BAD_REQUEST
    assert speaker_tag.order_product_relations.count() == 0


@pytest.mark.django_db
def test_assign_dry_run_counts_targets_without_changing(api_client, speaker_tag, order_factory):
    order = order_factory(status="completed")

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?order_id={order.id}&dry_run=true")

    assert response.json() == {"affected": 1, "changed": 1}
    assert not order.products.get().tags.exists()


@pytest.mark.django_db
def test_tag_list_shows_how_many_order_products_have_the_tag(api_client, speaker_tag, order_factory):
    speaker_tag.order_product_relations.add(order_factory(status="completed").products.get())

    [row] = api_client.get(LIST_URL).json()["results"]

    assert row["assigned_count"] == 1


@pytest.mark.django_db
@pytest.mark.parametrize(("value", "expected_status"), [("yes", 200), ("on", 200), ("maybe", 400)])
def test_assign_dry_run_accepts_drf_booleans_and_rejects_unknown(
    api_client, speaker_tag, order_factory, value, expected_status
):
    order = order_factory(status="completed")

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?order_id={order.id}&dry_run={value}")

    assert response.status_code == expected_status
    assert not speaker_tag.order_product_relations.exists()


@pytest.mark.django_db
def test_assign_counts_only_order_products_that_actually_change(api_client, speaker_tag, order_factory):
    already, fresh = order_factory(status="completed"), order_factory(status="completed")
    speaker_tag.order_product_relations.add(already.products.get())

    response = api_client.post(f"{_assign_url(speaker_tag.id)}?order_id={already.id},{fresh.id}&dry_run=true")

    assert response.json() == {"affected": 2, "changed": 1}


@pytest.mark.django_db
def test_dry_run_on_missing_tag_is_404(api_client, order_factory):
    order = order_factory(status="completed")

    response = api_client.post(f"{_assign_url(uuid.uuid4())}?order_id={order.id}&dry_run=true")

    assert response.status_code == 404


@pytest.mark.django_db
def test_order_list_and_product_notifications_filter_by_tag(api_client, speaker_tag, order_factory):
    template = EmailNotificationTemplate.objects.create(
        code="tag-notice", title="t", sent_from="from@example.com", data=json.dumps({"title": "t", "body": "b"})
    )
    tagged, _ = order_factory(status="completed"), order_factory(status="completed")
    speaker_tag.order_product_relations.add(tagged.products.get())

    orders = api_client.get(reverse("v1:admin-shop-order-list"), {"tag_id": str(speaker_tag.id)}).json()["results"]
    preview = OrderProductNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(template.id)}, params={"tag_id": str(speaker_tag.id)}
    )

    assert [o["id"] for o in orders] == [str(tagged.id)]
    assert [r["key"] for r in preview.json()["recipients"]] == [str(tagged.products.get().id)]
