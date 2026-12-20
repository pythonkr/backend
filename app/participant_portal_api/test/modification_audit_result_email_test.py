import pytest
from allauth.account.models import EmailAddress
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from event.presentation.models import Presentation
from model_bakery import baker
from notification.models import EmailNotificationHistorySentTo, EmailNotificationTemplate
from notification.models.base import NotificationStatus
from participant_portal_api.models import REJECT_REASON_FALLBACK, ModificationAudit
from rest_framework import status
from rest_framework.test import APIClient
from user.models import UserExt

URL = "/v1/admin-api/participant_portal_api/modificationaudit/{audit_id}/{action}/"


@pytest.fixture(autouse=True)
def _templates(db):
    EmailNotificationTemplate.objects.filter(code__startswith="modification_audit_").update(
        sent_from="pycon@example.com"
    )


@pytest.fixture
def requester(db) -> UserExt:
    return UserExt.objects.create_user(username="requester", email="requester@example.com", nickname_ko="홍길동")


@pytest.fixture
def admin_client(db) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=UserExt.objects.create_superuser(username="admin", email="admin@example.com"))
    return client


def _create_audit(requester: UserExt, instance) -> ModificationAudit:
    audit = ModificationAudit.objects.create(
        instance_type=ContentType.objects.get_for_model(instance),
        instance_id=str(instance.pk),
        original_data={},
        modification_data={},
    )
    ModificationAudit.objects.filter(pk=audit.pk).update(created_by=requester)
    return audit


@pytest.fixture
def audit(requester) -> ModificationAudit:
    return _create_audit(requester, baker.make(Presentation, title_ko="작은 <자동화>", title_en="Small Automation"))


@pytest.fixture
def review(admin_client, django_capture_on_commit_callbacks):
    def _review(audit: ModificationAudit, action: str, data: dict | None = None):
        with django_capture_on_commit_callbacks(execute=True):
            response = admin_client.patch(URL.format(audit_id=audit.id, action=action), data=data or {}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data

    return _review


def test_approval_is_mailed_to_requester(review, audit, settings):
    review(audit, "approve")

    [message] = mail.outbox
    assert message.to == ["requester@example.com"]
    assert "승인" in message.subject
    for expected in ("홍길동", "발표 / Session", "작은 &lt;자동화&gt; / Small Automation"):
        assert expected in message.body
    assert f'href="{settings.FRONTEND_DOMAIN.participant}/modification-audit/{audit.id}"' in message.body
    assert "{{" not in message.body
    assert EmailNotificationHistorySentTo.objects.get().status == NotificationStatus.SENT


def test_rejection_is_mailed_with_escaped_multiline_reason(review, audit):
    review(audit, "reject", {"reason": "첫 줄 <b>\n둘째 줄"})

    [message] = mail.outbox
    assert "반려" in message.subject
    assert "첫 줄 &lt;b&gt;<br>둘째 줄" in message.body


def test_rejection_without_reason_uses_fallback(review, audit):
    review(audit, "reject")

    assert REJECT_REASON_FALLBACK in mail.outbox[0].body


def test_profile_audit_uses_nickname(review, requester):
    review(_create_audit(requester, requester), "reject")

    assert "프로필 / Profile" in mail.outbox[0].body


def test_falls_back_to_verified_email_address(review, audit, requester):
    UserExt.objects.filter(pk=requester.pk).update(email="")
    EmailAddress.objects.filter(user=requester).update(email="social@example.com", verified=True)

    review(audit, "approve")

    assert mail.outbox[0].to == ["social@example.com"]


def test_review_succeeds_without_template(review, audit):
    EmailNotificationTemplate.objects.filter(code="modification_audit_approved").delete()

    review(audit, "approve")

    audit.refresh_from_db()
    assert audit.status == ModificationAudit.Status.APPROVED
    assert not mail.outbox
