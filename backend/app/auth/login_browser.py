from uuid import UUID

from fastapi import Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import settings


COOKIE_NAME = "password_login_browser"
COOKIE_LIFETIME = 30 * 24 * 60 * 60
_signer = URLSafeTimedSerializer(settings.session_secret, salt="chickenfaight.password-login-browser.v1")


def remember_password_browser(response: Response, user_id: UUID, tag: str) -> None:
    """Give a browser that verified a password access to that account's return path."""
    response.set_cookie(
        COOKIE_NAME,
        _signer.dumps({"uid": user_id.hex, "tag": tag.lower()}),
        max_age=COOKIE_LIFETIME,
        path="/auth/login",
        secure=settings.secure_cookies,
        httponly=True,
        samesite="lax",
    )


def remembered_account(request: Request, tag: str) -> UUID | None:
    """Verify the hint and bind it to the requested tag for rate limiting only."""
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie:
        return None
    try:
        value = _signer.loads(cookie, max_age=COOKIE_LIFETIME)
        if isinstance(value, dict) and value.get("tag") == tag and isinstance(value.get("uid"), str):
            return UUID(hex=value["uid"])
    except (BadData, ValueError):
        return None
    return None
