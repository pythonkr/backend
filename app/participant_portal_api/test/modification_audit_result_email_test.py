import json
import threading
from contextlib import suppress

import pytest
from admin_api.serializers.modification_audit import ModificationAuditApprovalAdminSerializer
from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.db import connections
from event.presentation.models import Presentation, PresentationSpeaker
from model_bakery import baker
from notification.models import EmailNotificationHistorySentTo, EmailNotificationTemplate
from notification.models.base import NotificationStatus
from participant_portal_api.models import REJECT_REASON_FALLBACK, ModificationAudit
from participant_portal_api.serializers.modification_audit import ModificationAuditCancelPortalSerializer
from rest_framework import status
from rest_framework.test import APIClient
from user.models import UserExt
from user.models.merge import UserMergeHistory

SEED_DIR = settings.BASE_DIR / "notification" / "seed"
PORTAL_URL = "/v1/participant-portal/"
URL = "/v1/admin-api/participant_portal_api/modificationaudit/{audit_id}/{action}/"


@pytest.fixture(autouse=True)
def _templates(db):
    # 마이그레이션 시드는 --reuse-db + transactional 테스트에서 보존되지 않으므로 직접 보장.
    for path in SEED_DIR.glob("modification_audit_*.email.json"):
        seed = json.loads(path.read_text(encoding="utf-8"))
        EmailNotificationTemplate.objects.update_or_create(
            code=seed["code"],
            defaults={"title": seed["title"], "sent_from": "pycon@example.com", "data": json.dumps(seed["data"])},
        )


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


def test_approval_is_mailed_to_requester(review, audit):
    review(audit, "approve")

    [message] = mail.outbox
    assert message.to == ["requester@example.com"]
    assert "승인" in message.subject
    for expected in ("한글이름", "발표 / Session", "작은 &lt;자동화&gt; / Small Automation"):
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


def test_mail_failure_is_reported_with_audit_id(review, audit, caplog):
    EmailNotificationTemplate.objects.filter(code="modification_audit_approved").update(sent_from="")

    review(audit, "approve")

    assert not mail.outbox
    [record] = [r for r in caplog.records if r.name == "slack_logger"]
    assert str(audit.id) in record.getMessage()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("other_action", ["approve", "cancel"])
def test_concurrent_results_apply_only_once(monkeypatch, audit, superuser, requester, other_action):
    both_validated = threading.Barrier(2)

    def wait_for_other_request(validate):
        def _validate(self, attrs):
            attrs = validate(self, attrs)
            with suppress(threading.BrokenBarrierError):
                both_validated.wait(timeout=0.5)
            return attrs

        return _validate

    for serializer_class in (ModificationAuditApprovalAdminSerializer, ModificationAuditCancelPortalSerializer):
        monkeypatch.setattr(serializer_class, "validate", wait_for_other_request(serializer_class.validate))

    requests = {
        "approve": (superuser, URL.format(audit_id=audit.id, action="approve")),
        "cancel": (requester, f"{PORTAL_URL}modification-audit/{audit.id}/cancel/"),
    }
    status_codes = []

    def send(action: str) -> None:
        user, url = requests[action]
        try:
            status_codes.append(_portal_client(user).patch(url, data={"reason": ""}, format="json").status_code)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=send, args=(action,)) for action in ("approve", other_action)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert sorted(status_codes) == [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST]
    audit.refresh_from_db()
    assert len(mail.outbox) == int(audit.status == ModificationAudit.Status.APPROVED)


@pytest.fixture
def final_account(requester):
    """requester → middle → final 로 두 번 병합하는 함수. 최종 계정을 반환한다."""

    def _merge() -> UserExt:
        UserExt.objects.filter(pk=requester.pk).update(email="")
        middle, final = (
            UserExt.objects.create_user(username=name, email=f"{name}@example.com", nickname_ko=name)
            for name in ("middle", "final")
        )
        for source, target in ((requester, middle), (middle, final)):
            source.refresh_from_db()
            UserMergeHistory.objects.create(source=source, target=target).merge()
        return final

    return _merge


def _portal_client(user: UserExt) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_merged_requester_gets_mail_and_can_open_presentation_audit(review, requester, final_account):
    speaker = baker.make(
        PresentationSpeaker, user=requester, presentation=baker.make(Presentation, title_ko="이전 제목")
    )
    url = f"{PORTAL_URL}presentation/{speaker.presentation_id}/"
    payload = {"title_ko": "새 제목", "speakers": [{"id": str(speaker.id), "biography_ko": "새 소개", "image": None}]}
    response = _portal_client(requester).patch(url, data=payload, format="json")
    assert response.status_code == status.HTTP_200_OK, response.data
    audit = ModificationAudit.objects.get()

    client = _portal_client(final_account())
    pending = client.get(url).json()
    assert pending["requested_modification_audit_id"] == str(audit.id)
    assert [s["biography_ko"] for s in pending["speakers"]] == ["새 소개"]

    review(audit, "approve")

    [message] = mail.outbox
    assert message.to == ["final@example.com"]
    assert "안녕하세요, final님" in message.body
    preview = client.get(f"{PORTAL_URL}modification-audit/{audit.id}/preview/").json()
    for side in ("original", "modified"):
        assert [s["id"] for s in preview[side]["speakers"]] == [str(speaker.id)]


def test_profile_audit_of_merged_account_can_only_be_rejected(review, admin_client, requester, final_account):
    audit = _create_audit(requester, requester)
    final_account()

    response = admin_client.patch(URL.format(audit_id=audit.id, action="approve"), data={}, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
    audit.refresh_from_db()
    assert audit.status == ModificationAudit.Status.REQUESTED
    assert not mail.outbox

    review(audit, "reject", {"reason": "병합된 계정"})
    assert mail.outbox[0].to == ["final@example.com"]


def test_admin_audit_list_shows_requester_and_filters_by_type(admin_client, audit, requester):
    url = "/v1/admin-api/participant_portal_api/modificationaudit/"

    [row] = admin_client.get(url, {"instance_type": "presentation"}).json()["results"]

    assert row["requester_id"] == requester.id
    assert admin_client.get(url, {"instance_type": "userext"}).json()["results"] == []
    assert admin_client.get(url, {"instance_type": "unknown"}).status_code == status.HTTP_400_BAD_REQUEST


def test_admin_audit_list_resolves_merged_requesters_without_extra_queries(
    admin_client, audit, requester, django_assert_max_num_queries
):
    url = "/v1/admin-api/participant_portal_api/modificationaudit/"
    with django_assert_max_num_queries(20) as captured:
        admin_client.get(url)
    baseline = len(captured)

    merged_into = baker.make(UserExt, username="merged-into")
    UserExt.objects.filter(pk=requester.pk).update(merged_to=merged_into)
    with django_assert_max_num_queries(baseline) as captured:
        [row] = admin_client.get(url).json()["results"]

    assert row["requester_id"] == merged_into.id
