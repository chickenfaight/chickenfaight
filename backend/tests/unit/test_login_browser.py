from dataclasses import replace
from uuid import uuid4

from fastapi import Request, Response
from itsdangerous import TimestampSigner

from app.auth import login_browser
from app.auth.login_browser import COOKIE_LIFETIME, COOKIE_NAME, remember_password_browser, remembered_account


def test_browser_hint_expires_and_uses_secure_login_cookie(monkeypatch):
    monkeypatch.setattr(login_browser, "settings", replace(login_browser.settings, secure_cookies=True))
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 100)
    user_id = uuid4()
    response = Response()
    remember_password_browser(response, user_id, "MixedCase")
    value, attributes = response.headers["set-cookie"].split(";", 1)
    assert value.startswith(f"{COOKIE_NAME}=")
    assert "Secure" in attributes
    assert f"Max-Age={COOKIE_LIFETIME}" in attributes
    request = Request({"type": "http", "headers": [(b"cookie", value.encode())]})
    assert remembered_account(request, "mixedcase") == user_id

    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: 101 + COOKIE_LIFETIME)
    assert remembered_account(request, "mixedcase") is None
