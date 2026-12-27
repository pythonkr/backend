import pytest
from core.route.dev.set_cookie import dev_set_cookie
from django.conf import settings

LOCAL_ORIGIN = "http://localhost:5173"


def _post(rf, *, name: str = settings.SESSION_COOKIE_NAME, origin: str | None = LOCAL_ORIGIN, **data: str):
    headers = {"origin": origin} if origin else {}
    return dev_set_cookie(rf.post("/dev/set-cookie/", {"name": name, "value": "v", **data}, headers=headers))


@pytest.mark.parametrize("origin", [LOCAL_ORIGIN, "https://local.dev.pycon.kr:5174"])
def test_sets_session_cookie_for_local_frontend(rf, origin):
    response = _post(rf, origin=origin)

    assert response.status_code == 200
    assert response.cookies[settings.SESSION_COOKIE_NAME].value == "v"


def test_cookie_attributes_come_from_settings(rf, settings):
    settings.SESSION_COOKIE_DOMAIN = "pycon.kr"

    response = _post(rf, domain="evil.example", max_age="1")

    cookie = response.cookies[settings.SESSION_COOKIE_NAME]
    assert (cookie["domain"], cookie["max-age"]) == ("pycon.kr", settings.SESSION_COOKIE_AGE)


@pytest.mark.parametrize("origin", [None, "null", "https://evil.example", "https://dev.pycon.kr"])
def test_rejects_other_origins(rf, origin):
    response = _post(rf, origin=origin)

    assert response.status_code == 403
    assert not response.cookies


@pytest.mark.parametrize("name", ["", "PYCONKR_BACKEND_sessionid", "other"])
def test_rejects_other_cookie_names(rf, name):
    response = _post(rf, name=name)

    assert response.status_code == 400
    assert not response.cookies
