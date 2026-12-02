import datetime
import logging

from core.logger.formatter.slack import SlackJsonFormatter


def test_slack_formatter_timestamp_has_utc_offset_and_milliseconds():
    created = datetime.datetime(2026, 12, 2, 3, 57, 10, 4000, tzinfo=datetime.UTC)
    record = logging.LogRecord("slack_logger", logging.WARNING, __file__, 1, "msg", None, None)
    record.created = created.timestamp()

    slack_blocks = SlackJsonFormatter().format(record)

    time_text = slack_blocks[2]["fields"][0]["text"].removeprefix("*Timestamp*\n```").removesuffix("```")
    # 로컬 시각에 "Z" 를 붙이고 msecs 를 0 패딩 없이 찍던 버그(.4 = 4ms) 회귀 방지.
    assert datetime.datetime.fromisoformat(time_text) == created
