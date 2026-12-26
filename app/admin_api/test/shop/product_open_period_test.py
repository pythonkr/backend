import pytest
from django.urls import reverse
from shop.product.models import Product
from shop.serializers.cart_validation import ProductOrderableCheckSerializer
from shop.test.helpers import make_serializer_context

PERIOD_FIELDS = ("visible_starts_at", "visible_ends_at", "orderable_starts_at", "orderable_ends_at")


@pytest.fixture
def open_product(non_ticket_product) -> Product:
    Product.objects.filter(pk=non_ticket_product.pk).update(**dict.fromkeys(PERIOD_FIELDS))
    return Product.objects.get(pk=non_ticket_product.pk)


@pytest.mark.django_db
def test_product_without_periods_is_visible_and_orderable(open_product, customer_user):
    serializer = ProductOrderableCheckSerializer(
        data={"product": str(open_product.id), "options": []}, context=make_serializer_context(customer_user)
    )

    assert open_product in Product.objects.filter_visible_now()
    assert open_product.current_status == Product.CurrentStatus.ACTIVE
    assert serializer.is_valid(), serializer.errors


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (Product.CurrentStatus.ACTIVE, True),
        (Product.CurrentStatus.OUT_OF_VISIBLE_PERIOD, False),
        (Product.CurrentStatus.OUT_OF_ORDERABLE_PERIOD, False),
    ],
)
def test_admin_status_filter_treats_empty_period_as_unlimited(api_client, open_product, status, expected):
    response = api_client.get(reverse("v1:admin-shop-product-list"), {"status": status})

    assert (str(open_product.id) in {row["id"] for row in response.json()["results"]}) is expected


@pytest.mark.django_db
def test_admin_can_clear_product_periods(api_client, non_ticket_product):
    response = api_client.patch(
        reverse("v1:admin-shop-product-detail", kwargs={"pk": non_ticket_product.pk}),
        dict.fromkeys(PERIOD_FIELDS),
        format="json",
    )

    assert response.status_code == 200, response.json()
    assert {field: response.json()[field] for field in PERIOD_FIELDS} == dict.fromkeys(PERIOD_FIELDS)
