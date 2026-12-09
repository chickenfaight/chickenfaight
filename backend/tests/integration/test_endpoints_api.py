"""Saved model endpoints (BYOK, US15): each player's own, keys encrypted and never returned."""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.rate_limit import reset_rate_limits
from app.inference.endpoint_client import CheckResult
from app.models import ModelEndpoint
from app.services import endpoint_secrets

URL = "/v1/endpoints"
GOOD = {"name": "My Llama", "base_url": "https://api.example.com/v1/", "model": "llama-3.1-70b", "api_key": "sk-live-123"}


@pytest.fixture(autouse=True)
def encryption_key(monkeypatch):
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: (b"k" * 32,))


async def test_save_list_and_never_return_the_key(client, log_in, make_user, db_session):
    user = await make_user("owner")
    log_in(user)
    response = await client.post(URL, json=GOOD)
    assert response.status_code == 201
    saved = response.json()
    assert (saved["name"], saved["base_url"], saved["model"], saved["has_key"]) == ("My Llama", "https://api.example.com/v1", "llama-3.1-70b", True)
    assert "sk-live-123" not in response.text and "api_key" not in saved
    listed = await client.get(URL)
    assert [row["id"] for row in listed.json()] == [saved["id"]] and "sk-live-123" not in listed.text
    row = await db_session.scalar(select(ModelEndpoint).where(ModelEndpoint.user_id == user.id))
    assert b"sk-live-123" not in row.api_key_encrypted
    assert endpoint_secrets.decrypt(row.api_key_encrypted, endpoint_id=row.id, user_id=user.id) == "sk-live-123"


async def test_other_players_endpoints_are_invisible(client, log_in, make_user):
    log_in(await make_user("owner"))
    saved = (await client.post(URL, json=GOOD)).json()
    log_in(await make_user("snoop"))
    assert (await client.get(URL)).json() == []
    for method, path, body in (("PATCH", f"{URL}/{saved['id']}", {"name": "x"}), ("DELETE", f"{URL}/{saved['id']}", None),
                               ("POST", f"{URL}/{saved['id']}/test", None)):
        response = await client.request(method, path, json=body)
        assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND"


@pytest.mark.parametrize("field, value", [
    ("base_url", "http://api.example.com/v1"), ("base_url", "ftp://api.example.com"), ("base_url", "https:///v1"),
    ("base_url", "https://user:pass@api.example.com/v1"), ("base_url", "https://api.example.com/v1?x=1"),
    ("base_url", "https://127.0.0.1/v1"), ("base_url", "https://10.0.0.5/v1"), ("base_url", "https://localhost:8080/v1"),
    ("base_url", "https://[::1]/v1"), ("base_url", "https://169.254.169.254/latest"), ("base_url", "https://printer.local/v1"),
    ("name", "   "), ("name", "x" * 65), ("model", "has space"), ("model", ""), ("api_key", "sk with space"),
])
async def test_invalid_endpoints_are_refused(client, log_in, make_user, field, value):
    log_in(await make_user("owner"))
    response = await client.post(URL, json={**GOOD, field: value})
    assert response.status_code == 422 and response.json()["code"] == "ENDPOINT_INVALID", response.text


async def test_changing_the_url_needs_the_key_again(client, log_in, make_user, db_session):
    user = await make_user("owner")
    log_in(user)
    saved = (await client.post(URL, json=GOOD)).json()
    path = f"{URL}/{saved['id']}"
    response = await client.patch(path, json={"base_url": "https://evil.example.net/v1"})
    assert response.status_code == 422 and response.json()["code"] == "ENDPOINT_KEY_REQUIRED"
    # Renaming keeps the key; a new URL with the key, or with the key removed, is fine.
    assert (await client.patch(path, json={"name": "Renamed"})).json()["has_key"] is True
    moved = await client.patch(path, json={"base_url": "https://other.example.net/v1", "api_key": "sk-new"})
    assert moved.status_code == 200 and moved.json()["base_url"] == "https://other.example.net/v1"
    row = await db_session.get(ModelEndpoint, saved["id"], populate_existing=True)
    assert endpoint_secrets.decrypt(row.api_key_encrypted, endpoint_id=row.id, user_id=user.id) == "sk-new"
    cleared = await client.patch(path, json={"api_key": None})
    assert cleared.json()["has_key"] is False
    assert (await client.patch(path, json={"base_url": "https://third.example.net/v1"})).status_code == 200
    assert (await client.patch(path, json={})).status_code == 422
    assert (await client.patch(path, json={"name": None})).status_code == 422


async def test_delete_and_the_ten_endpoint_limit(client, log_in, make_user):
    log_in(await make_user("owner"))
    ids = [(await client.post(URL, json={**GOOD, "name": f"E{i}"})).json()["id"] for i in range(10)]
    assert (await client.post(URL, json=GOOD)).status_code == 429  # a burst of 10 saves
    reset_rate_limits()
    response = await client.post(URL, json=GOOD)
    assert response.status_code == 409 and response.json()["code"] == "ENDPOINT_LIMIT"
    assert (await client.delete(f"{URL}/{ids[0]}")).status_code == 204
    assert len((await client.get(URL)).json()) == 9


async def test_keys_need_an_encryption_key(client, log_in, make_user, monkeypatch):
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: ())
    log_in(await make_user("owner"))
    response = await client.post(URL, json=GOOD)
    assert response.status_code == 503 and response.json()["code"] == "BYOK_UNAVAILABLE"
    assert (await client.post(URL, json={**GOOD, "api_key": None})).status_code == 201  # keyless still works


async def test_checking_an_endpoint_records_the_result(client, log_in, make_user):
    log_in(await make_user("owner"))
    saved = (await client.post(URL, json=GOOD)).json()
    check = AsyncMock(return_value=CheckResult(False, "ENDPOINT_UNAUTHORIZED", "The endpoint rejected the API key.", 40))
    with patch("app.services.endpoints.check_endpoint", check):
        response = await client.post(f"{URL}/{saved['id']}/test")
    assert response.json() == {"ok": False, "code": "ENDPOINT_UNAUTHORIZED", "detail": "The endpoint rejected the API key.", "latency_ms": 40}
    assert check.call_args.args[0].api_key == "sk-live-123"  # decrypted only for the request
    listed = (await client.get(URL)).json()[0]
    assert listed["last_test_ok"] is False and listed["last_tested_at"] is not None


async def test_checks_and_changes_are_rate_limited(client, log_in, make_user):
    log_in(await make_user("hammer"))
    saved = (await client.post(URL, json=GOOD)).json()
    check = AsyncMock(return_value=CheckResult(True, None, "Connected. The model answered.", 5))
    with patch("app.services.endpoints.check_endpoint", check):
        statuses = [(await client.post(f"{URL}/{saved['id']}/test")).status_code for _ in range(6)]
    assert statuses[:5] == [200] * 5 and statuses[5] == 429
    reset_rate_limits()
    statuses = [(await client.patch(f"{URL}/{saved['id']}", json={"name": f"Name {i}"})).status_code for i in range(11)]
    assert statuses[:10] == [200] * 10 and statuses[10] == 429


async def test_byom_queue_takes_exactly_one_of_device_or_endpoint(client, log_in, make_user):
    from app.main import app
    from app.services.arena import BYOM_ARENA_ID
    user = await make_user("queuer")
    log_in(user)
    saved = (await client.post(URL, json=GOOD)).json()
    queue = "/v1/match/queue"
    both = await client.post(queue, json={"model_id": str(BYOM_ARENA_ID), "endpoint_id": saved["id"], "bilc_id": str(uuid4())})
    assert both.status_code == 422
    missing = await client.post(queue, json={"model_id": str(BYOM_ARENA_ID), "endpoint_id": str(uuid4())})
    assert missing.status_code == 404
    response = await client.post(queue, json={"model_id": str(BYOM_ARENA_ID), "endpoint_id": saved["id"]})
    assert response.status_code == 202 and response.json()["queue"]["mode"] == "byom"
    [entry] = app.state.matchmaker.byom_queue
    assert (entry.device_id, str(entry.endpoint_id), entry.size_class) == (None, saved["id"], "large")
