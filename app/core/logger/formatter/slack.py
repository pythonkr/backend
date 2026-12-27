import datetime
import logging
import re
import traceback
import types
import typing

from core.external_apis.slack import blocks
from core.logger.util.django_helper import default_json_dumps

ExcInfoType: typing.TypeAlias = tuple[type[BaseException] | None, BaseException | None, types.TracebackType | None]

DEFAULT_SLACK_LOG_FORMAT = "[%(levelname)s]\t%(asctime)s.%(msecs)dZ\t%(levelno)s\t%(message)s\n"
DEFAULT_SLACK_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

# 비밀번호 재설정·이메일 인증 키와 소셜 로그인 코드는 주소에 들어 있다.
_URL_CREDENTIAL = re.compile(r"(/(?:reset/key|email/confirm)/|[?&](?:code|otp|token)=)[^/?&#\s\"'`]+")


def _mask_url_credentials(text: str) -> str:
    return _URL_CREDENTIAL.sub(r"\1***", text)


class SlackJsonFormatter(logging.Formatter):
    """
    SlackJsonFormatter formats log records as JSON strings for Slack BlockKit.
    example:
    >>> logger.info("This is a log message", extra={"data": {"key": "value"}})
    {
        "blocks": [
            {"type": "header", "text": {"type": "plain_text", "text": ":pencil: 로그[INFO]", "emoji": true}},
            {"type": "section", "text": {"type": "plain_text", "text": "This is a log message", "emoji": true}},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": "*Timestamp*\n```2024-07-20T21:24:20.296+09:00```"}
                ]
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": "*key1*\n```\"value1\"```"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*key2*\n```\"value2\"```"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*Traceback<Exception>*\n```...```"}}
        ]
    }
    """

    def __init__(
        self,
        fmt: str = DEFAULT_SLACK_LOG_FORMAT,
        datefmt: str = DEFAULT_SLACK_DATE_FORMAT,
        style: typing.Literal["%", "{", "$"] = "%",
        validate: bool = True,
        *,
        defaults: typing.Any | None = None,
    ):
        super().__init__(fmt=fmt, datefmt=datefmt, style=style, validate=validate, defaults=defaults)

    def formatException(self, exc_info: ExcInfoType) -> blocks.SlackSectionParentBlock:  # type: ignore[override]
        exc_type, exc_value, _ = exc_info
        return blocks.SlackSectionParentBlock(
            text=blocks.SlackCodeChildBlock(
                title=f"Traceback<{exc_type.__name__}>",
                text=_mask_url_credentials("\n".join(traceback.format_exception(exc_value))),
            )
        )

    def format(self, record: logging.LogRecord) -> list[blocks.SlackParentBlockType]:  # type: ignore[override]
        record.message = record.getMessage()
        if self.usesTime():
            record.asctime = self.formatTime(record, self.datefmt)

        header_text = (
            f":pencil: 로그 [{record.levelname}]"
            if record.levelname != "ERROR"
            else f":rotating_light: 에러 발생! [{record.levelname}]"
        )
        time_text = datetime.datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds")

        slack_block = blocks.SlackBlocks(
            blocks=[
                blocks.SlackHeaderParentBlock(text=blocks.SlackPlainTextChildBlock(text=header_text)),
                blocks.SlackSectionParentBlock(
                    text=blocks.SlackPlainTextChildBlock(text=_mask_url_credentials(record.message))
                ),
                blocks.SlackSectionParentBlock(
                    fields=[
                        blocks.SlackCodeChildBlock(title="Timestamp", text=time_text),
                    ],
                ),
            ]
        )
        if extra_data := record.__dict__.get("data"):
            for key, value in extra_data.items():
                text = str(value) if isinstance(value, (str, int, float, bool)) else default_json_dumps(value)
                block = blocks.SlackSectionParentBlock(
                    text=blocks.SlackCodeChildBlock(title=key, text=_mask_url_credentials(text))
                )
                slack_block.blocks.append(block)
        if record.exc_info:
            slack_block.blocks.append(self.formatException(record.exc_info))

        return slack_block.to_dict()["blocks"]
