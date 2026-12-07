"""Chickens and device models: each saved endpoint and model a device offers has a name and a chicken;
a device can offer several models and queue with one; profiles show them all, and owners can remove
(hide) a device model and restore it."""
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.auth.bilc import BilcIdentity
from app.main import app
from app.models import BilcDeviceModel
from app.schemas import Hello
from app.services import endpoint_secrets
from app.services.arena import BYOM_ARENA_ID
from app.services.bilc import BilcService
from app.services.bilc_connections import Assignment, BilcConnections
from fake_bilc import HELLO

DEVICES = "/v1/bilc/devices"
QUEUE = "/v1/match/queue"
SMALL = {"name": "qwen3:1.7b", "context_length": 4096, "metadata": {"parameter_size": "1.7B"}}
COWBOY = {"color": "mint", "shape": "chonk", "hat": "cowboy"}


@pytest.fixture(autouse=True)
def encryption_key(monkeypatch):
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: (b"k" * 32,))


def hello(*extra: dict) -> Hello:
    return Hello.model_validate({**HELLO, "models": [HELLO["model"], *extra]})


async def paired(client, log_in, owner) -> UUID:
    log_in(owner)
    code = (await client.post("/v1/bilc/pairing-codes")).json()["code"]
    body = {"pairing_code": code, "device_name": "laptop", "platform": "linux/amd64", "client_version": "0.1.0"}
    return UUID((await client.post("/v1/bilc/register", json=body)).json()["bilc_id"])


async def say_hello(db_session, owner, device_id: UUID, message: Hello) -> None:
    """Record HELLO and mark the device connected, as its socket would."""
    identity = BilcIdentity(device_id=device_id, user_id=owner.id)
    assert await BilcService(db_session).record_hello(identity, message)
    app.state.bilc_connections.connections[device_id] = SimpleNamespace(identity=identity, hello=message)


async def test_hello_models_become_rows_with_the_default_first(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    [device] = (await client.get(DEVICES)).json()
    assert [(m["local_name"], m["name"], m["size_class"]) for m in device["models"]] == [
        ("llama3.2:3b", "llama3.2:3b", "small"), ("qwen3:1.7b", "qwen3:1.7b", "small"),
    ]
    assert "chicken" not in device and device["models"][0]["hidden"] is False

    # A model the device stops offering leaves the list, and comes back with its name and chicken.
    model_id = device["models"][1]["id"]
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"name": "Quinn", "chicken": COWBOY})).status_code == 200
    await say_hello(db_session, owner, device_id, hello())
    assert [m["local_name"] for m in (await client.get(DEVICES)).json()[0]["models"]] == ["llama3.2:3b"]
    await say_hello(db_session, owner, device_id, hello(SMALL))
    back = (await client.get(DEVICES)).json()[0]["models"][1]
    assert (back["id"], back["name"], back["chicken"]) == (model_id, "Quinn", COWBOY)
    rows = await db_session.scalars(select(BilcDeviceModel).where(BilcDeviceModel.device_id == device_id))
    assert len(list(rows)) == 2


async def test_older_clients_offer_their_one_model(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, Hello.model_validate(HELLO))
    [model] = (await client.get(DEVICES)).json()[0]["models"]
    assert model["local_name"] == "llama3.2:3b"


async def test_model_looks_are_validated(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello())
    model_id = (await client.get(DEVICES)).json()[0]["models"][0]["id"]
    response = await client.patch(f"/v1/bilc/models/{model_id}", json={"name": "  Big Bertha ", "chicken": COWBOY})
    assert (response.json()["name"], response.json()["chicken"]) == ("Big Bertha", COWBOY)
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"chicken": {**COWBOY, "hat": "sombrero"}})).status_code == 422
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"name": "​"})).status_code == 422
    # Devices themselves have no chicken or name to edit; their models sit under them.
    assert (await client.patch(f"{DEVICES}/{device_id}", json={"name": "x"})).status_code == 405


async def test_a_removed_model_leaves_the_profile_and_play_until_restored(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    model_id = (await client.get(DEVICES)).json()[0]["models"][1]["id"]
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"hidden": True})).json()["hidden"] is True
    # Still offered by the device: a new HELLO keeps it removed, and the owner still sees it to restore.
    await say_hello(db_session, owner, device_id, hello(SMALL))
    listed = (await client.get(DEVICES)).json()[0]["models"]
    assert len(listed) == 2 and (listed[1]["id"], listed[1]["hidden"]) == (model_id, True)
    assert [m["model"] for m in (await client.get(f"/v1/users/by-tag/{owner.tag}")).json()["models"]] == ["llama3.2:3b"]
    response = await client.post(QUEUE, json={"model_id": str(BYOM_ARENA_ID), "bilc_model_id": model_id})
    assert response.status_code == 404
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"hidden": False})).json()["hidden"] is False
    assert len((await client.get(f"/v1/users/by-tag/{owner.tag}")).json()["models"]) == 2
    log_in(await make_user("snoop"))
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"hidden": True})).status_code == 404


async def test_model_names_reset_and_stay_private_to_their_owner(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello())
    model_id = (await client.get(DEVICES)).json()[0]["models"][0]["id"]
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"name": "Lil Llama"})).json()["name"] == "Lil Llama"
    assert (await client.patch(f"/v1/bilc/models/{model_id}", json={"name": None})).json()["name"] == "llama3.2:3b"
    log_in(await make_user("snoop"))
    for target in (model_id, str(uuid4())):
        response = await client.patch(f"/v1/bilc/models/{target}", json={"chicken": COWBOY})
        assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND"


async def test_queue_with_one_of_a_devices_models(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    big = {"name": "llama3.3:70b", "context_length": 8192, "metadata": {"parameter_size": "70B"}}
    await say_hello(db_session, owner, device_id, hello(big))
    model_id = (await client.get(DEVICES)).json()[0]["models"][1]["id"]
    response = await client.post(QUEUE, json={"model_id": str(BYOM_ARENA_ID), "bilc_model_id": model_id})
    assert response.status_code == 202
    [entry] = app.state.matchmaker.byom_queue
    assert (entry.device_id, entry.device_model, entry.size_class) == (device_id, "llama3.3:70b", "large")

    # Exactly one of device, device model, or endpoint.
    app.state.matchmaker.cancel(owner.id)
    both = {"model_id": str(BYOM_ARENA_ID), "bilc_model_id": model_id, "bilc_id": str(device_id)}
    assert (await client.post(QUEUE, json=both)).status_code == 422


async def test_a_model_the_device_stopped_offering_cannot_queue(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    model_id = (await client.get(DEVICES)).json()[0]["models"][1]["id"]
    app.state.bilc_connections.connections[device_id].hello = hello()  # a newer HELLO without it
    response = await client.post(QUEUE, json={"model_id": str(BYOM_ARENA_ID), "bilc_model_id": model_id})
    assert response.status_code == 409 and response.json()["code"] == "BILC_OFFLINE"


def test_match_assign_names_the_model_only_when_chosen():
    match_id = uuid4()
    chosen = BilcConnections.assign_payload(Assignment(match_id, "pro", "Topic", model="qwen3:1.7b"))
    assert chosen == {"match_id": str(match_id), "side": "pro", "topic": "Topic", "model": "qwen3:1.7b"}
    assert "model" not in BilcConnections.assign_payload(Assignment(match_id, "pro", "Topic"))


async def test_profiles_show_every_model_as_its_chicken_without_urls(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    from app.models import BilcDevice
    (await db_session.get(BilcDevice, device_id)).name = "Desk PC"
    await db_session.commit()
    endpoint = (await client.post("/v1/endpoints", json={
        "name": "Groq Llama", "base_url": "https://api.secret-host.example/v1", "model": "llama-3.1-8b", "api_key": "sk-1",
    })).json()
    assert (await client.patch(f"/v1/endpoints/{endpoint['id']}", json={"chicken": COWBOY})).json()["chicken"] == COWBOY

    log_in(await make_user("visitor"))
    response = await client.get(f"/v1/users/by-tag/{owner.tag}")
    models = response.json()["models"]
    assert models[2]["id"] == endpoint["id"]
    assert [(m["kind"], m["name"], m["model"], m["device_name"]) for m in models] == [
        ("device", "llama3.2:3b", "llama3.2:3b", "Desk PC"),
        ("device", "qwen3:1.7b", "qwen3:1.7b", "Desk PC"),
        ("endpoint", "Groq Llama", "llama-3.1-8b", None),
    ]
    assert models[2]["chicken"] == COWBOY
    assert "secret-host" not in response.text and "linux" not in response.text


async def test_a_new_chicken_keeps_the_endpoint_test_result(client, log_in, make_user, db_session):
    from app.models import ModelEndpoint

    owner = await make_user("owner")
    log_in(owner)
    saved = (await client.post("/v1/endpoints", json={"name": "E", "base_url": "https://api.example.com/v1", "model": "m"})).json()
    row = await db_session.get(ModelEndpoint, UUID(saved["id"]))
    row.last_test_ok = True
    await db_session.commit()
    assert (await client.patch(f"/v1/endpoints/{saved['id']}", json={"chicken": COWBOY})).json()["last_test_ok"] is True
    assert (await client.patch(f"/v1/endpoints/{saved['id']}", json={"chicken": None})).status_code == 422
