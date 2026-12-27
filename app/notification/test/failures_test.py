import importlib
from smtplib import SMTPRecipientsRefused, SMTPServerDisconnected

import httpx
import pytest
from core.external_apis.__interface__ import NotificationRecipientError, NotificationSendError
from django.apps import apps
from django.template import TemplateSyntaxError
from notification.failures import FailureCategory, NotificationTemplateError, classify_failure
from notification.models import EmailNotificationHistory, EmailNotificationTemplate
from notification.models.base import NotificationStatus

backfill_migration = importlib.import_module("notification.migrations.0008_sent_to_failure_category")


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            NotificationRecipientError("SMS send failed: +8869=-2019 RecipientNo is invalid."),
            FailureCategory.INVALID_RECIPIENT,
        ),
        (SMTPRecipientsRefused({"a@example.com": (550, b"no such user")}), FailureCategory.INVALID_RECIPIENT),
        (NotificationSendError("Alimtalk send failed: 010=-1028 too long"), FailureCategory.REJECTED),
        (httpx.ConnectTimeout("timed out"), FailureCategory.CONNECTION),
        (SMTPServerDisconnected("Connection unexpectedly closed"), FailureCategory.CONNECTION),
        (NotificationTemplateError("rendered without required context variables: ['name']"), FailureCategory.TEMPLATE),
        (TemplateSyntaxError("Unclosed tag"), FailureCategory.TEMPLATE),
        (RuntimeError("boom"), FailureCategory.UNKNOWN),
    ],
)
def test_classify_failure_by_exception_type(error, expected):
    assert classify_failure(error) == expected


@pytest.mark.django_db
def test_migration_backfills_category_of_existing_failures_from_traceback():
    template = EmailNotificationTemplate.objects.create(
        code="c", title="t", sent_from="f@example.com", data='{"title":"t","body":"b"}'
    )
    history = EmailNotificationHistory.objects.create_for_recipients(
        template=template, recipients=[{"recipient": "a@example.com", "context": {}}]
    )
    history.sent_to_list.update(
        status=NotificationStatus.FAILED,
        failure_reason="Traceback\nhttpx.ConnectTimeout: timed out\n",
        failure_category=None,
    )

    backfill_migration.backfill_failure_category(apps, None)

    assert history.sent_to_list.get().failure_category == FailureCategory.CONNECTION
