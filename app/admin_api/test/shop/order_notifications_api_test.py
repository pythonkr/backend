import pytest
from admin_api.filtersets.shop.orders import OrderAdminFilterSet
from admin_api.test.helpers import OrderNotificationsAdminApi
from django.urls import reverse
from notification.models.email import EmailNotificationHistory, EmailNotificationTemplate
from rest_framework.status import HTTP_200_OK, HTTP_201_CREATED, HTTP_400_BAD_REQUEST, HTTP_403_FORBIDDEN
from shop.order.models import CustomerInfo


@pytest.mark.django_db
def test_notification_preview_rejects_non_superuser(customer_client):
    response = OrderNotificationsAdminApi(http_client=customer_client).preview({})
    assert response.status_code == HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_notification_send_rejects_non_superuser(customer_client):
    response = OrderNotificationsAdminApi(http_client=customer_client).send({})
    assert response.status_code == HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_notification_preview_returns_recipients_for_completed_order(api_client, order_email_template, order_factory):
    completed_order = order_factory(status="completed")
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    # 서버에서 isoformat 문자열로 변환된 채로 응답 / DB 저장 (JSONField datetime 미지원 회피).
    first_paid_at_str = completed_order.first_paid_at.isoformat()
    body = response.json()
    assert body.pop("preview_token")
    assert body == {
        "template_variables": ["customer_email", "customer_name", "first_paid_price", "order_name"],
        "recipients": [
            {
                "recipient": "customer@example.com",
                "context": {
                    "order_name": "파이콘 한국 2026 티켓",
                    "first_paid_at": first_paid_at_str,
                    "first_paid_price": 10000,
                    "customer_name": "홍길동",
                    "customer_phone": "01012345678",
                    "customer_email": "customer@example.com",
                    "customer_organization": "",
                    "성함": "홍길동",
                    "성명": "홍길동",
                    "소속": "",
                },
                "dedupe_key": str(completed_order.id),
                "key": str(completed_order.id),
                "merged_keys": [str(completed_order.id)],
                "product_name": completed_order.name,
                "status": "결제 완료",
                "missing_variables": [],
                "conflicting_variables": [],
            }
        ],
        "skipped": [],
        "breakdown": [{"product_name": completed_order.name, "status": "결제 완료", "count": 1}],
    }


@pytest.mark.django_db
def test_notification_preview_includes_free_completed_order(api_client, order_email_template, order_factory):
    order = order_factory(status="completed", product_price=0, imp_id=None)
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )

    assert response.status_code == HTTP_200_OK
    body = response.json()
    assert body.pop("preview_token")
    assert body == {
        "template_variables": ["customer_email", "customer_name", "first_paid_price", "order_name"],
        "recipients": [
            {
                "recipient": order.customer_info.email,
                "context": {
                    "order_name": order.name,
                    "first_paid_at": order.first_paid_at.isoformat(),
                    "first_paid_price": 0,
                    "customer_name": order.customer_info.name,
                    "customer_phone": order.customer_info.phone,
                    "customer_email": order.customer_info.email,
                    "customer_organization": "",
                    "성함": order.customer_info.name,
                    "성명": order.customer_info.name,
                    "소속": "",
                },
                "dedupe_key": str(order.id),
                "key": str(order.id),
                "merged_keys": [str(order.id)],
                "product_name": order.name,
                "status": "결제 완료",
                "missing_variables": [],
                "conflicting_variables": [],
            }
        ],
        "skipped": [],
        "breakdown": [{"product_name": order.name, "status": "결제 완료", "count": 1}],
    }


@pytest.mark.django_db
def test_notification_preview_rejects_unknown_template_id(api_client, order_factory):
    order_factory(status="completed")
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": "00000000-0000-0000-0000-000000000000"}
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json() == {
        "type": "validation_error",
        "errors": [{"code": "invalid", "detail": "Template not found.", "attr": "template_id"}],
    }


@pytest.mark.django_db
def test_notification_preview_skips_refunded_orders_by_default(api_client, order_email_template, order_factory):
    order = order_factory(status="refunded")
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()["recipients"] == []
    assert response.json()["skipped"] == [
        {
            "key": str(order.id),
            "merged_keys": [str(order.id)],
            "recipient": order.customer_info.email,
            "product_name": order.name,
            "status": "전액 환불함",
            "skip_code": "refunded",
            "skip_reason": "환불된 건입니다.",
        }
    ]


@pytest.mark.django_db
def test_notification_preview_includes_refunded_orders_when_requested(api_client, order_email_template, order_factory):
    order = order_factory(status="refunded")
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id), "include_refunded": True}
    )
    assert response.status_code == HTTP_200_OK
    [recipient] = response.json()["recipients"]
    assert recipient["recipient"] == order.customer_info.email


@pytest.mark.django_db
def test_notification_preview_excludes_unpaid_orders(api_client, order_email_template, order_factory):
    order_factory(status="cart")
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()["recipients"] == []


@pytest.mark.django_db
def test_notification_send_creates_history_for_completed_order(api_client, order_email_template, order_factory):
    order_factory(status="completed")
    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_201_CREATED

    # NotificationHistoryBase.send() 의 Celery dispatch 는 on_commit 등록만 — test transaction rollback 으로 fire 안 됨.
    # 즉 SentTo 레코드까지 생성됐는지로 endpoint contract 확인.
    history_id = response.json()["id"]
    history = EmailNotificationHistory.objects.get(id=history_id)
    assert history.template_id == order_email_template.id
    assert history.sent_to_list.filter(recipient="customer@example.com").exists()


@pytest.mark.django_db
def test_notification_preview_skips_order_without_customer_info(api_client, order_email_template, order_factory):
    completed_order = order_factory(status="completed")
    CustomerInfo.objects.filter(order=completed_order).hard_delete()
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()["recipients"] == []
    [skipped] = response.json()["skipped"]
    assert (skipped["key"], skipped["skip_code"]) == (str(completed_order.id), "no_contact")


@pytest.mark.django_db
def test_notification_preview_skips_order_with_empty_recipient_field(api_client, order_email_template, order_factory):
    completed_order = order_factory(status="completed")
    completed_order.customer_info.email = ""
    completed_order.customer_info.save()
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()["recipients"] == []
    [skipped] = response.json()["skipped"]
    assert (skipped["key"], skipped["skip_code"]) == (str(completed_order.id), "no_contact")


@pytest.mark.django_db
def test_notification_preview_skips_order_with_no_active_products(api_client, order_email_template, order_factory):
    completed_order = order_factory(status="completed")
    completed_order.products.first().delete()
    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()["recipients"] == []


@pytest.mark.django_db
def test_notification_send_rejects_when_no_eligible_recipients(api_client, order_email_template, order_factory):
    completed_order = order_factory(status="completed")
    CustomerInfo.objects.filter(order=completed_order).hard_delete()
    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert "발송 대상이 없습니다" in str(response.json())


@pytest.mark.django_db
def test_notification_send_rejects_when_recipients_have_missing_template_variables(
    api_client, superuser, order_factory
):
    order_factory(status="completed")
    template = EmailNotificationTemplate.objects.create(
        code="coupon",
        title="쿠폰",
        sent_from="from@example.com",
        data='{"title":"쿠폰","from_":"f","send_to":"{{ customer_email }}","body":"{{ coupon_code }}"}',
        created_by=superuser,
        updated_by=superuser,
    )
    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(template.id)}
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert "missing_context_variables" in str(response.json())


@pytest.mark.django_db
def test_notification_send_delivers_each_order_of_same_customer(api_client, order_email_template, order_factory):
    orders = [order_factory(status="completed") for _ in range(2)]
    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(order_email_template.id)}
    )
    assert response.status_code == HTTP_201_CREATED
    history = EmailNotificationHistory.objects.get(id=response.json()["id"])
    assert {s.dedupe_key for s in history.sent_to_list.all()} == {str(o.id) for o in orders}


@pytest.mark.django_db
def test_notification_send_unique_recipient_sends_once_per_customer(api_client, order_email_template, order_factory):
    for _ in range(2):
        order_factory(status="completed")
    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(order_email_template.id), "unique_recipient": True}
    )
    assert response.status_code == HTTP_201_CREATED
    history = EmailNotificationHistory.objects.get(id=response.json()["id"])
    assert history.sent_to_list.get().recipient == "customer@example.com"


@pytest.mark.django_db
def test_notification_query_count_does_not_grow_with_targets(
    api_client, order_email_template, order_factory, django_assert_max_num_queries
):
    for _ in range(10):
        order_factory(status="completed")
    api = OrderNotificationsAdminApi(http_client=api_client)
    payload = {"channel": "email", "template_id": str(order_email_template.id)}

    with django_assert_max_num_queries(8):
        assert len(api.preview(payload).json()["recipients"]) == 10
    with django_assert_max_num_queries(20):
        response = api.send(payload)
    assert len(response.json()["sent_to_list"]) == 10

    with django_assert_max_num_queries(4):
        detail = api_client.get(reverse("v1:admin-notification-email-history-detail", args=[response.json()["id"]]))
    assert len(detail.json()["sent_to_list"]) == 10


_UUID = "00000000-0000-0000-0000-000000000000"
_TIME = "2026-01-01T00:00:00+09:00"
ORDER_FILTER_SAMPLES = {
    **dict.fromkeys(["id", "user_unique_id", "product_id", "category_id", "category_group_id", "event_id"], _UUID),
    **dict.fromkeys(["name", "email", "imp_id"], "a"),
    "user_id": "1",
    "status": "completed",
    **dict.fromkeys(
        [
            f"{field}_{side}"
            for field in ("created_at", "first_paid_at", "status_changed_at")
            for side in ("after", "before")
        ],
        _TIME,
    ),
    "price_min": "0",
    "price_max": "1",
    "id_prefix": "0000",
    "search": "a",
    "tag_id": _UUID,
    "import_batch": _UUID,
}


def test_order_filter_samples_cover_every_filter():
    assert set(ORDER_FILTER_SAMPLES) == set(OrderAdminFilterSet.Meta.fields)


@pytest.mark.django_db
@pytest.mark.parametrize("name", ORDER_FILTER_SAMPLES)
def test_notification_preview_accepts_every_order_filter(api_client, order_email_template, order_factory, name):
    order_factory(status="completed")

    response = OrderNotificationsAdminApi(http_client=api_client).preview(
        {"channel": "email", "template_id": str(order_email_template.id)}, params={name: ORDER_FILTER_SAMPLES[name]}
    )

    assert response.status_code == HTTP_200_OK


@pytest.mark.django_db
def test_notification_send_summarises_missing_variables_first(api_client, superuser, order_factory):
    order_factory(status="completed")
    template = EmailNotificationTemplate.objects.create(
        code="coupon2", title="쿠폰", sent_from="from@example.com", data='{"title":"t","body":"{{ coupon_code }}"}'
    )

    response = OrderNotificationsAdminApi(http_client=api_client).send(
        {"channel": "email", "template_id": str(template.id)}
    )

    [summary, *rows] = response.json()["errors"]
    assert (summary["attr"], summary["code"]) == ("non_field_errors", "missing_context_variables")
    assert summary["detail"] == "비어 있는 템플릿 변수가 있는 대상이 1건 있습니다: coupon_code"
    assert [(r["attr"], r["detail"]) for r in rows] == [
        ("missing_context_variables.0.recipient", "customer@example.com"),
        ("missing_context_variables.0.missing_variables", "coupon_code"),
    ]
