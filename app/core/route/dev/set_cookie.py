from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

_RESPONSE_BODY = """\
<!doctype html>
<html>
<head>
  <meta charset=utf-8>
  <title>Synced</title>
</head>
<body>
  <h2>.pycon.kr scope cookie sync complete</h2>
  <p>You can close this tab and proceed with the social login.</p>
</body>
</html>"""


@csrf_exempt
@require_http_methods(["POST"])
def dev_set_cookie(request: HttpRequest) -> HttpResponse:
    # 쿠키가 .pycon.kr 전체에 적용되므로 로컬 프론트에서 이 서버의 세션 쿠키를 맞추는 용도로만 허용한다.
    if request.headers.get("Origin") not in settings.COOKIE_TRUSTED_ORIGIN_SET:
        return HttpResponseForbidden("origin not allowed")
    if request.POST.get("name", "").strip() != settings.SESSION_COOKIE_NAME:
        return HttpResponseBadRequest("name not allowed")
    if not (value := request.POST.get("value", "").strip()):
        return HttpResponseBadRequest("value required")

    response = HttpResponse(_RESPONSE_BODY, content_type="text/html; charset=utf-8")
    response.set_cookie(
        settings.SESSION_COOKIE_NAME,
        value,
        max_age=settings.SESSION_COOKIE_AGE,
        domain=settings.SESSION_COOKIE_DOMAIN,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=settings.SESSION_COOKIE_HTTPONLY,
        samesite=settings.SESSION_COOKIE_SAMESITE,
    )
    return response
