from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from re import compile as re_compile
from typing import Any, TypedDict

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import models
from notification.channels import NotificationChannel
from notification.models.base import Recipient

_PHONE_SEPARATOR_RE = re_compile(r"[\s\-().]")
# `+8210…`, `+82010…`, `8210…` → `010…`. `+` 없는 82 는 휴대폰 번호일 때만 국가 번호로 본다.
_KOREA_COUNTRY_CODE_RE = re_compile(r"^(?:\+820?|820?(?=1[016-9]\d{7,8}$))")
_DOMESTIC_PHONE_RE = re_compile(r"^0\d{8,11}$")
_FOREIGN_PHONE_RE = re_compile(r"^\+\d{8,15}$")


class SkipCode(models.TextChoices):
    EXCLUDED = "excluded", "직접 제외했습니다."
    REFUNDED = "refunded", "환불된 건입니다."
    NO_CONTACT = "no_contact", "연락처가 없습니다."
    INVALID_RECIPIENT = "invalid_recipient", "연락처 형식이 올바르지 않습니다."


def normalize_recipient(channel: NotificationChannel, value: str) -> str:
    if channel is NotificationChannel.EMAIL:
        return value.strip()
    return _KOREA_COUNTRY_CODE_RE.sub("0", _PHONE_SEPARATOR_RE.sub("", value))


def get_recipient_identity(recipient: str) -> str:
    """같은 사람인지 비교하는 값. 정규화된 수신처를 넣는다."""
    return recipient.casefold()


def get_recipient_error(channel: NotificationChannel, recipient: str) -> str | None:
    """정규화된 수신처로 이 채널 발송이 불가능하면 그 이유를 돌려준다."""
    if channel is NotificationChannel.EMAIL:
        try:
            validate_email(recipient)
        except ValidationError:
            return "이메일 형식이 올바르지 않습니다."
        return None

    if _DOMESTIC_PHONE_RE.match(recipient):
        return None
    if not _FOREIGN_PHONE_RE.match(recipient):
        return "전화번호 형식이 올바르지 않습니다."
    # NHN SMS 는 해외 번호를 -2019 로 거부하지만 알림톡은 받는다.
    if channel is NotificationChannel.NHN_CLOUD_SMS:
        return "해외 번호로는 문자를 보낼 수 없습니다."
    return None


def get_own_contact(channel: NotificationChannel, user: object) -> str:
    """시험 발송을 받을 운영진 본인의 연락처. 문자·알림톡은 계정에 저장한 휴대폰 번호를 쓴다."""
    raw = getattr(user, "email" if channel is NotificationChannel.EMAIL else "phone", None) or ""
    return normalize_recipient(channel, raw)


@dataclass
class RecipientRow:
    key: str
    recipient: str
    context: dict[str, Any]
    dedupe_key: str = ""
    product_name: str = ""
    status: str = ""

    merged_keys: list[str] = field(default_factory=list)
    missing_variables: list[str] = field(default_factory=list)
    conflicting_variables: list[str] = field(default_factory=list)
    # 호출하는 쪽에서 미리 채우면 그대로 제외된다 (예: 환불된 건).
    skip_code: SkipCode | None = None
    recipient_error: str | None = None

    def __post_init__(self) -> None:
        self.merged_keys = self.merged_keys or [self.key]

    @property
    def skip_reason(self) -> str:
        return self.recipient_error or (self.skip_code.label if self.skip_code else "")

    def to_recipient(self) -> Recipient:
        return {"recipient": self.recipient, "context": self.context, "dedupe_key": self.dedupe_key}


class BreakdownItem(TypedDict):
    product_name: str
    status: str
    count: int


@dataclass(frozen=True)
class ResolvedRecipients:
    recipients: list[RecipientRow]
    skipped: list[RecipientRow]
    breakdown: list[BreakdownItem]


def _merge_rows(rows: list[RecipientRow], variables: set[str], first_value_variables: set[str]) -> RecipientRow:
    first, context, conflicting = rows[0], dict(rows[0].context), []
    for name in sorted(variables):
        if not (values := [row.context[name] for row in rows if name in row.context]):
            continue
        context[name] = values[0]
        if name not in first_value_variables and any(value != values[0] for value in values):
            conflicting.append(name)
    return replace(
        first,
        context=context,
        dedupe_key="",
        merged_keys=[row.key for row in rows],
        conflicting_variables=conflicting,
    )


def resolve_recipients(
    rows: Iterable[RecipientRow],
    *,
    channel: NotificationChannel,
    template_variables: set[str],
    unique_recipient: bool = False,
    first_value_variables: Iterable[str] = (),
    excluded_keys: Iterable[str] = (),
    recipient_overrides: dict[str, str] | None = None,
) -> ResolvedRecipients:
    """발송 후보를 실제로 보낼 목록과 제외 목록으로 나눈다. 미리보기와 발송이 같은 결과를 쓰도록 이 함수만 거친다.

    `unique_recipient` 면 key 하나로 한 제외·주소 변경이 그 사람의 모든 건에 적용된다 — 대표 건에만 적용하면
    나머지 건이 예전 주소로 나간다.
    """
    rows, excluded, overrides = list(rows), set(excluded_keys), recipient_overrides or {}

    def is_person(row: RecipientRow) -> bool:
        # 연락처가 없거나 잘못된 건끼리는 값이 같아도 같은 사람으로 볼 수 없다.
        return unique_recipient and get_recipient_error(channel, row.recipient) is None

    for row in rows:
        row.recipient = normalize_recipient(channel, row.recipient)
    person_overrides = {
        get_recipient_identity(r.recipient): overrides[r.key] for r in rows if r.key in overrides and is_person(r)
    }
    for row in rows:
        if override := overrides.get(row.key) or person_overrides.get(get_recipient_identity(row.recipient)):
            row.recipient = normalize_recipient(channel, override)
    excluded_people = {get_recipient_identity(r.recipient) for r in rows if r.key in excluded and is_person(r)}

    sendable: list[RecipientRow] = []
    skipped: list[RecipientRow] = []
    for row in rows:
        if not row.skip_code:
            if row.key in excluded or get_recipient_identity(row.recipient) in excluded_people:
                row.skip_code = SkipCode.EXCLUDED
            elif not row.recipient:
                row.skip_code = SkipCode.NO_CONTACT
            elif error := get_recipient_error(channel, row.recipient):
                row.skip_code, row.recipient_error = SkipCode.INVALID_RECIPIENT, error
        (skipped if row.skip_code else sendable).append(row)

    counts = Counter((row.product_name, row.status) for row in sendable)

    if unique_recipient:
        confirmed = set(first_value_variables)

        def merge(targets: list[RecipientRow]) -> list[RecipientRow]:
            groups: dict[tuple[SkipCode | None, str], list[RecipientRow]] = {}
            for row in targets:
                group_key = get_recipient_identity(row.recipient) if is_person(row) else row.key
                groups.setdefault((row.skip_code, group_key), []).append(row)
            return [_merge_rows(group, template_variables, confirmed) for group in groups.values()]

        sendable, skipped = merge(sendable), merge(skipped)

    for row in sendable:
        row.missing_variables = sorted(template_variables - row.context.keys())

    return ResolvedRecipients(
        recipients=sendable,
        skipped=skipped,
        breakdown=[
            {"product_name": product_name, "status": status, "count": count}
            for (product_name, status), count in counts.most_common()
        ],
    )
