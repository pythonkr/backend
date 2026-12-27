import logging

import pytest
from core.middleware.request_response_logger import RequestResponseLogger
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse


def _slack_messages(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "slack_logger"]


@pytest.mark.django_db
def test_view_raised_404_is_not_sent_to_slack(client, caplog):
    # allauth 는 HEADLESS_ONLY 일 때 제공자별 로그인 뷰 안에서 Http404 를 던진다.
    with caplog.at_level(logging.ERROR, logger="slack_logger"):
        response = client.get("/accounts/google/login/")

    assert response.status_code == 404
    assert _slack_messages(caplog) == []


def test_unexpected_exception_is_sent_to_slack(rf, caplog):
    request = rf.get("/")
    request.user = AnonymousUser()

    with caplog.at_level(logging.ERROR, logger="slack_logger"):
        RequestResponseLogger(lambda _: HttpResponse()).process_exception(request, ValueError("boom"))

    assert _slack_messages(caplog) == ["요청 처리 중 예외가 발생했습니다."]
