import pytest
from document.test.conftest import certificate_issuable_opr, certificate_template, issued_document  # noqa: F401
from notification.models import EmailNotificationTemplate
from shop.conftest import (  # noqa: F401
    anon_client,
    customer_client,
    donation_product,
    mock_portone_kcp_receipt,
    mock_portone_register,
    mock_portone_req_cancel_payment,
    modifiable_option_relation,
    non_ticket_opr,
    non_ticket_product,
    open_product,
    option,
    option_group,
    order_factory,
    other_client,
    other_user,
    products_by_status,
    single_product_cart,
    staff_client,
    staff_user,
    tag,
    ticket_opr,
    ticket_product,
    used_ticket_opr,
)


@pytest.fixture
def order_email_template(superuser) -> EmailNotificationTemplate:
    # `send_payment_completed_notifications` Celery task 와 동일한 Order-derived 변수만 사용 —
    # admin send/preview API 도 동일한 변수를 자동 노출하므로 context_override 없이 발송 가능.
    return EmailNotificationTemplate.objects.create(
        code="order-payment-completed",
        title="결제 완료",
        sent_from="from@example.com",
        data=(
            '{"title":"{{ order_name }} 결제 완료",'
            '"from_":"f",'
            '"send_to":"{{ customer_email }}",'
            '"body":"{{ customer_name }}님 {{ first_paid_price }}원 결제 완료"}'
        ),
        created_by=superuser,
        updated_by=superuser,
    )
