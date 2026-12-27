import pytest
from core.logger.util.django_helper import get_request_log_data, get_response_log_data
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse


def test_get_response_log_data_parses_json_body():
    response = HttpResponse(content=b'{"a": 1}', content_type="application/json")
    assert get_response_log_data(response)["body"] == {"a": 1}


def test_get_response_log_data_keeps_text_body_as_string():
    response = HttpResponse(content=b"<html>hi</html>", content_type="text/html")
    assert get_response_log_data(response)["body"] == "<html>hi</html>"


def test_get_response_log_data_does_not_crash_on_binary_body():
    # 0xda 는 utf-8 로 디코딩할 수 없어 json.loads 가 UnicodeDecodeError 를 던지던 케이스
    pdf_bytes = b"%PDF-1.4\xda\xde\xad\xbe\xef"
    response = HttpResponse(content=pdf_bytes, content_type="application/pdf")

    body = get_response_log_data(response)["body"]

    assert isinstance(body, str)
    assert body == f"Binary response body ({len(pdf_bytes)} bytes) is not logged."


@pytest.fixture
def post(rf):
    def _post(data, **kwargs):
        request = rf.post("/login/password/", data, **kwargs)
        request.user = AnonymousUser()
        return get_request_log_data(request)

    return _post


@pytest.mark.parametrize(
    "name",
    [
        "Authorization",
        "Cookie",
        "X-API-Key",
        "X-API-Secret",
        "X-CSRFToken",
        "X-Email-Verification-Key",
        "X-Password-Reset-Key",
        "X-Session-Token",
    ],
)
def test_get_request_log_data_masks_credential_headers(post, name):
    headers = post({}, headers={name: "SENSITIVE", "User-Agent": "curl"})["headers"]

    assert "SENSITIVE" not in str(headers)
    assert headers["User-Agent"] == "curl"


@pytest.mark.parametrize(
    "body", ['{"password1": "SENSITIVE"}', "newPassword=SENSITIVE", '{"token": {"id_token": "SENSITIVE"}}']
)
def test_get_request_log_data_drops_body_with_credentials(post, body):
    assert "SENSITIVE" not in str(post(body, content_type="application/json"))


def test_get_request_log_data_masks_credential_query_params(post):
    query_params = post({}, query_params={"code": "SENSITIVE", "state": "s"})["query_params"]

    assert query_params == {"code": "***", "state": "s"}


def test_get_request_log_data_keeps_payment_webhook_body(post):
    body = '{"imp_uid": "imp_1", "merchant_uid": "order_1", "status": "paid"}'

    assert post(body, content_type="application/json")["body"] == body
