from uuid import UUID, uuid4

import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.auth import login_tag_limit
from app.auth.login_browser import COOKIE_NAME, remember_password_browser
from app.auth.passwords import hash_password, verify_password
from app.main import app
from app.models import User

SIGNUP = "/auth/signup"
LOGIN = "/auth/login"
ME = "/auth/me"


async def sign_up(client, tag="Rooster_42", password="correct horse", username="Rooster", **extra):
    return await client.post(SIGNUP, json={"tag": tag, "username": username, "password": password, **extra})


# POST /auth/signup

async def test_signup_creates_account_and_signs_in(client, db_session):
    response = await sign_up(client, email="hen@example.com")
    assert response.status_code == 204
    me = (await client.get(ME)).json()
    assert (me["tag"], me["username"]) == ("Rooster_42", "Rooster")
    user = await db_session.scalar(select(User).where(User.tag == "Rooster_42"))
    assert user.google_sub is None


async def test_password_is_stored_only_as_a_salted_hash(client, db_session):
    await sign_up(client, password="correct horse")
    user = await db_session.scalar(select(User).where(User.tag == "Rooster_42"))
    assert "correct horse" not in (user.password_hash + user.password_salt)
    assert verify_password("correct horse", user.password_salt, user.password_hash)
    # Same password, different salt, different hash.
    assert hash_password("correct horse")[1] != user.password_hash


async def test_signup_rejects_taken_tag_ignoring_case(client, make_user):
    await make_user("Rooster_42")
    response = await sign_up(client, tag="rooster_42")
    assert response.status_code == 409
    assert response.json()["code"] == "TAG_TAKEN"


async def test_signup_applies_username_rules(client):
    response = await sign_up(client, username="   ")
    assert response.status_code == 422
    assert response.json()["code"] == "USERNAME_INVALID"


async def test_signup_applies_tag_rules(client):
    response = await sign_up(client, tag="no spaces!")
    assert response.status_code == 422
    assert response.json()["code"] == "TAG_INVALID"


@pytest.mark.parametrize("body", [
    {},
    {"tag": "Rooster_42"},
    {"tag": "Rooster_42", "username": "Rooster", "password": "short"},
    {"tag": "Rooster_42", "username": "Rooster", "password": "x" * 129},
    {"tag": "Rooster_42", "username": "Rooster", "password_hash": "client-hashed"},
    {"tag": "Rooster_42", "password": "correct horse"},  # username is required
])
async def test_signup_rejects_malformed_bodies(client, body):
    assert (await client.post(SIGNUP, json=body)).status_code == 422


async def test_signup_is_rate_limited_per_ip(client):
    statuses = [(await sign_up(client, tag=f"hen_{i}")).status_code for i in range(6)]
    assert statuses == [204] * 5 + [429]


# POST /auth/login

async def test_login_with_correct_password(client):
    await sign_up(client)
    await client.post("/auth/logout")
    assert (await client.get(ME)).status_code == 401
    response = await client.post(LOGIN, json={"tag": "rooster_42", "password": "correct horse"})
    assert response.status_code == 204
    assert (await client.get(ME)).json()["tag"] == "Rooster_42"


@pytest.mark.parametrize(("tag", "password"), [
    ("Rooster_42", "wrong password"),  # wrong password
    ("nobody_here", "correct horse"),  # unknown tag
    ("google_only", "correct horse"),  # account without a password
])
async def test_failed_logins_look_identical(client, make_user, tag, password):
    await make_user("google_only")
    await sign_up(client)
    await client.post("/auth/logout")
    response = await client.post(LOGIN, json={"tag": tag, "password": password})
    assert response.status_code == 401
    assert response.json() == {"code": "INVALID_CREDENTIALS", "detail": "Incorrect tag or password."}
    assert (await client.get(ME)).status_code == 401


async def test_login_tag_limit_leaves_capacity_for_another_ip(client):
    await sign_up(client)
    await client.post("/auth/logout")
    client.cookies.delete(COOKIE_NAME, path=LOGIN)
    statuses = [
        (await client.post(LOGIN, json={"tag": tag, "password": "guess"})).status_code
        for tag in ["Rooster_42", "rooster_42"] * 3
    ]
    transport = ASGITransport(app=app, client=("192.0.2.10", 12345))
    async with AsyncClient(transport=transport, base_url=client.base_url) as other:
        response = await other.post(LOGIN, json={"tag": "ROOSTER_42", "password": "correct horse"})
        assert response.status_code == 204
        assert (await other.get(ME)).json()["tag"] == "Rooster_42"
    assert statuses == [401] * 4 + [429] * 2


async def test_remembered_browser_still_requires_password_when_shared_tag_budget_is_unavailable(client):
    response = await sign_up(client)
    assert response.status_code == 204
    browser_cookie = next(cookie for cookie in response.headers.get_list("set-cookie") if cookie.startswith(COOKIE_NAME))
    assert all(attribute in browser_cookie for attribute in ("HttpOnly", "Path=/auth/login", "SameSite=lax"))
    await client.post("/auth/logout")
    tag = "rooster_42"
    login_tag_limit.buckets[tag] = (0, login_tag_limit.clock())

    bad = await client.post(LOGIN, json={"tag": tag, "password": "wrong password"})
    assert bad.status_code == 401
    assert (await client.get(ME)).status_code == 401

    good = await client.post(LOGIN, json={"tag": tag.upper(), "password": "correct horse"})
    assert good.status_code == 204
    assert (await client.get(ME)).json()["tag"] == "Rooster_42"
    assert any(cookie.startswith(COOKIE_NAME) for cookie in good.headers.get_list("set-cookie"))


@pytest.mark.parametrize("hint_type", ["missing", "invalid", "different-tag", "previous-account"])
async def test_unrecognized_browser_keeps_the_shared_tag_budget(client, hint_type):
    await sign_up(client)
    user_id = (await client.get(ME)).json()["id"]
    await client.post("/auth/logout")
    client.cookies.delete(COOKIE_NAME, path=LOGIN)
    tag = "rooster_42"
    login_tag_limit.buckets[tag] = (0, login_tag_limit.clock())

    if hint_type != "missing":
        hint = "invalid"
        if hint_type != "invalid":
            response = Response()
            remember_password_browser(
                response, UUID(user_id) if hint_type == "different-tag" else uuid4(),
                "another_tag" if hint_type == "different-tag" else tag,
            )
            hint = response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
        client.cookies.set(COOKIE_NAME, hint, path=LOGIN)

    response = await client.post(LOGIN, json={"tag": tag, "password": "correct horse"})
    assert response.status_code == 429
    assert (await client.get(ME)).status_code == 401


async def test_login_is_rate_limited_per_tag_across_ips(client):
    for _ in range(4):
        assert (await client.post(LOGIN, json={"tag": "Rooster_42", "password": "guess"})).status_code == 401

    transport = ASGITransport(app=app, client=("192.0.2.10", 12345))
    async with AsyncClient(transport=transport, base_url=client.base_url) as other:
        assert (await other.post(LOGIN, json={"tag": "rooster_42", "password": "guess"})).status_code == 401
        response = await other.post(LOGIN, json={"tag": "rooster_42", "password": "guess"})
        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) > 0


async def test_login_is_rate_limited_per_ip(client):
    statuses = [
        (await client.post(LOGIN, json={"tag": f"tag_{i}", "password": "guess"})).status_code
        for i in range(11)
    ]
    assert statuses == [401] * 10 + [429]
