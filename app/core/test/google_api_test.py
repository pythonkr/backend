from types import SimpleNamespace
from unittest.mock import patch

from core.util.google_api import fetch_token_email
from httpx import HTTPError


def test_fetch_token_email_returns_none_when_google_fails():
    with (
        patch("core.util.google_api.fetch_token_info", side_effect=HTTPError("boom")),
        patch("core.util.google_api.httpx_get", side_effect=HTTPError("boom")),
    ):
        assert fetch_token_email("tok") is None


def test_fetch_token_email_falls_back_to_gmail_profile_without_email_scope():
    profile = SimpleNamespace(json=lambda: {"emailAddress": "mail@pycon.kr"})
    profile.raise_for_status = lambda: profile
    with (
        patch("core.util.google_api.fetch_token_info", return_value={"scope": "https://mail.google.com/"}),
        patch("core.util.google_api.httpx_get", return_value=profile) as mock_get,
    ):
        assert fetch_token_email("tok") == "mail@pycon.kr"
    assert mock_get.call_args.kwargs["headers"] == {"Authorization": "Bearer tok"}
