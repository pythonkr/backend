import pytest
from notification.channels import NotificationChannel
from notification.recipients import RecipientRow, get_recipient_error, normalize_recipient, resolve_recipients

EMAIL, SMS, ALIMTALK = (
    NotificationChannel.EMAIL,
    NotificationChannel.NHN_CLOUD_SMS,
    NotificationChannel.NHN_CLOUD_KAKAO_ALIMTALK,
)


@pytest.mark.parametrize(
    ("channel", "value", "expected"),
    [
        (SMS, "010-1234-5678", "01012345678"),
        (SMS, "+821012345678", "01012345678"),
        (SMS, "+82-010-1234-5678", "01012345678"),
        (SMS, "821012345678", "01012345678"),
        (SMS, "+8221234567", "021234567"),
        (ALIMTALK, "+82 10 1234 5678", "01012345678"),
        (SMS, "+886912345678", "+886912345678"),
        (SMS, "(010) 1234-5678", "01012345678"),
        (ALIMTALK, "+82 010 1234 5678", "01012345678"),
        (EMAIL, " User@Example.com ", "User@Example.com"),
    ],
)
def test_normalize_recipient(channel, value, expected):
    assert normalize_recipient(channel, value) == expected


@pytest.mark.parametrize(
    ("channel", "recipient", "is_valid"),
    [
        (SMS, "01012345678", True),
        (SMS, "+886912345678", False),
        (ALIMTALK, "+886912345678", True),
        (ALIMTALK, "홍길동", False),
        (SMS, "1234", False),
        (SMS, "021234567", False),
        (ALIMTALK, "07012345678", False),
        (ALIMTALK, "01012345678", True),
        (EMAIL, "a@example.com", True),
        (EMAIL, "a@example", False),
    ],
)
def test_get_recipient_error(channel, recipient, is_valid):
    assert (get_recipient_error(channel, recipient) is None) is is_valid


def _resolve(*contacts, **kwargs):
    rows = [RecipientRow(key=str(i), recipient=r, context=c, dedupe_key=str(i)) for i, (r, c) in enumerate(contacts)]
    return resolve_recipients(rows, **({"channel": EMAIL, "template_variables": {"name"}} | kwargs))


def test_unique_recipient_ignores_email_case_and_differences_outside_template():
    result = _resolve(
        ("A@example.com", {"name": "길동", "ticket": 1}),
        ("a@example.com", {"name": "길동", "ticket": 2}),
        unique_recipient=True,
    )
    [row] = result.recipients
    assert row.merged_keys == ["0", "1"]
    assert row.conflicting_variables == []
    assert result.breakdown == [{"product_name": "", "status": "", "count": 2}]


def test_unique_recipient_fills_variable_missing_in_first_row():
    [row] = _resolve(("a@example.com", {}), ("a@example.com", {"name": "길동"}), unique_recipient=True).recipients
    assert row.context == {"name": "길동"}
    assert row.missing_variables == row.conflicting_variables == []


def test_unique_recipient_uses_first_value_only_for_confirmed_variables():
    contacts = (("a@example.com", {"name": "길동"}), ("a@example.com", {"name": "Gildong"}))
    [row] = _resolve(*contacts, unique_recipient=True).recipients
    assert row.conflicting_variables == ["name"]

    [row] = _resolve(*contacts, unique_recipient=True, first_value_variables=["name"]).recipients
    assert (row.context, row.conflicting_variables) == ({"name": "길동"}, [])


def test_override_applies_before_merge_and_validation():
    result = _resolve(
        ("a@example.com", {"name": "길동"}),
        ("broken", {"name": "길동"}),
        unique_recipient=True,
        recipient_overrides={"1": "a@example.com"},
    )
    assert result.skipped == []
    assert [row.merged_keys for row in result.recipients] == [["0", "1"]]


TWO_TICKETS_AND_OTHER = (
    ("a@example.com", {"name": "길동"}),
    ("A@example.com", {"name": "길동"}),
    ("b@example.com", {"name": "철수"}),
)


def test_unique_recipient_override_by_key_moves_every_ticket_of_that_person():
    result = _resolve(*TWO_TICKETS_AND_OTHER, unique_recipient=True, recipient_overrides={"0": "new@example.com"})
    assert [(row.recipient, row.merged_keys) for row in result.recipients] == [
        ("new@example.com", ["0", "1"]),
        ("b@example.com", ["2"]),
    ]


def test_unique_recipient_exclude_by_key_removes_every_ticket_of_that_person():
    result = _resolve(*TWO_TICKETS_AND_OTHER, unique_recipient=True, excluded_keys=["0"])
    assert [row.recipient for row in result.recipients] == ["b@example.com"]
    assert [(row.key, row.merged_keys, row.skip_code) for row in result.skipped] == [("0", ["0", "1"], "excluded")]


def test_exclude_by_key_affects_only_that_ticket_without_unique_recipient():
    result = _resolve(*TWO_TICKETS_AND_OTHER, excluded_keys=["0"])
    assert [row.key for row in result.recipients] == ["1", "2"]


def test_unique_recipient_does_not_treat_missing_contacts_as_one_person():
    result = _resolve(
        ("", {"name": "길동"}),
        ("", {"name": "철수"}),
        unique_recipient=True,
        recipient_overrides={"0": "a@example.com"},
    )
    assert [row.recipient for row in result.recipients] == ["a@example.com"]
    assert [(row.key, row.skip_code) for row in result.skipped] == [("1", "no_contact")]


def test_unique_recipient_keeps_rows_with_same_invalid_contact_separate():
    contacts = (("broken", {"name": "길동"}), ("broken", {"name": "철수"}))
    result = _resolve(*contacts, unique_recipient=True)
    assert [(row.key, row.merged_keys) for row in result.skipped] == [("0", ["0"]), ("1", ["1"])]
