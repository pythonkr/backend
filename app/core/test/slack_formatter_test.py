import datetime
import logging

import pytest
from core.logger.formatter.slack import SlackJsonFormatter


def test_slack_formatter_timestamp_has_utc_offset_and_milliseconds():
    created = datetime.datetime(2026, 12, 2, 3, 57, 10, 4000, tzinfo=datetime.UTC)
    record = logging.LogRecord("slack_logger", logging.WARNING, __file__, 1, "msg", None, None)
    record.created = created.timestamp()

    slack_blocks = SlackJsonFormatter().format(record)

    time_text = slack_blocks[2]["fields"][0]["text"].removeprefix("*Timestamp*\n```").removesuffix("```")
    # 로컬 시각에 "Z" 를 붙이고 msecs 를 0 패딩 없이 찍던 버그(.4 = 4ms) 회귀 방지.
    assert datetime.datetime.fromisoformat(time_text) == created


@pytest.mark.parametrize(
    "url",
    [
        "/password/reset/key/SENSITIVE/",
        "https://accounts.pycon.kr/email/confirm/SENSITIVE/",
        "/accounts/google/login/callback/?state=s&code=SENSITIVE",
    ],
)
def test_slack_formatter_masks_credentials_in_urls(url):
    record = logging.LogRecord("django.request", logging.ERROR, __file__, 1, "Server Error (500): %s", (url,), None)
    record.data = {"request": {"path": url, "headers": {"Referer": url}}}
    try:
        raise ValueError(url)
    except ValueError as e:
        record.exc_info = (type(e), e, e.__traceback__)

    assert "SENSITIVE" not in str(SlackJsonFormatter().format(record))
