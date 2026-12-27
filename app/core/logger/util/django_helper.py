import contextlib
import functools
import json
import re

from django.http.request import HttpRequest, RawPostDataException
from django.http.response import HttpResponseBase
from rest_framework.request import Request

default_json_dumps = functools.partial(
    json.dumps,
    skipkeys=True,
    ensure_ascii=False,
    default=lambda o: o.__dict__ if hasattr(o, "__dict__") else str(o),
)

_CREDENTIAL_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "x-api-key",
        "x-api-secret",
        "x-csrftoken",
        "x-email-verification-key",
        "x-password-reset-key",
        "x-session-token",
    }
)
_CREDENTIAL_PARAMS = frozenset({"code", "otp", "token"})
_CREDENTIAL_BODY = re.compile("passw|(id|access|refresh)_token", re.IGNORECASE)


def get_request_log_data(request: HttpRequest | Request) -> dict[str, str | dict]:
    # Request에 headers와 body의 크기를 합쳐서 100kib가 넘는 경우, 로깅을 하지 않도록 수정해야 합니다.
    try:
        body = request.data if isinstance(request, Request) else request.body.decode("utf-8", "ignore")
    except RawPostDataException:
        body = "Request body is not readable."
    if _CREDENTIAL_BODY.search(str(body)):
        body = "Request body is filtered out as it contains credentials."

    user = None
    if request.user.is_authenticated:
        user = getattr(request.user, "username", None)

    request_data = {
        "method": request.method,
        "path": request.path,
        "user": user,
        "query_params": {k: "***" if k in _CREDENTIAL_PARAMS else v for k, v in request.GET.items()},
        "headers": {k: "***" if k.lower() in _CREDENTIAL_HEADERS else v for k, v in request.headers.items()},
        "body": body,
    }
    with contextlib.suppress(json.JSONDecodeError):
        if json.dumps(request_data).encode("utf-8").__sizeof__() > 102400:
            request_data["query_params"] = "Query params are filtered out due to large size."
            request_data["headers"] = "Request headers are filtered out due to large size."
            request_data["body"] = "Request body is filtered out due to large size."

    return request_data


def get_response_log_data(response: HttpResponseBase) -> dict[str, int | str | dict]:
    response_body = getattr(response, "content", getattr(response, "streaming_content", "Couldn't get response body"))
    if isinstance(response_body, bytes) and response_body:
        try:
            response_body = json.loads(response_body)
        except json.JSONDecodeError:
            response_body = response_body.decode("utf-8", "ignore")
        except UnicodeDecodeError:
            # 파일 다운로드 등 바이너리 응답은 디코딩이 불가능하므로 본문 대신 크기만 남김
            response_body = f"Binary response body ({len(response_body)} bytes) is not logged."

    with contextlib.suppress(json.JSONDecodeError, TypeError):
        if json.dumps(response_body).encode("utf-8").__sizeof__() > 102400:
            response_body = "Response body is filtered out due to large size."

    return {
        "status_code": response.status_code,
        "headers": dict(response.headers),
        "body": response_body,
    }
