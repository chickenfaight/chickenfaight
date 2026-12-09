"""Chickens and device models: each saved endpoint and model a device offers has a name and a chicken;
a device can offer several models and queue with one; profiles show them all, and removing a model on
the website stops the device offering it (MODEL_REMOVE), now or after its next HELLO."""
from dataclasses import dataclass, field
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


@dataclass
class FakeSocket:
    """A connected device as `BilcConnections` sees it, recording what it's sent."""
    identity: BilcIdentity
    hello: Hello
    withdrawn: set[str] = field(default_factory=set)
    sent: list[tuple[str, dict]] = field(default_factory=list)

    async def send(self, type_: str, payload: dict) -> None:
        self.sent.append((type_, payload))


async def say_hello(db_session, owner, device_id: UUID, message: Hello) -> FakeSocket:
    """Record HELLO and mark the device connected, as its socket would."""
    identity = BilcIdentity(device_id=device_id, user_id=owner.id)
    removed = await BilcService(db_session).record_hello(identity, message)
    assert removed is not None
    socket = FakeSocket(identity, message, set(removed))
    app.state.bilc_connections.connections[device_id] = socket
    return socket


async def test_hello_models_become_rows_with_the_default_first(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    [device] = (await client.get(DEVICES)).json()
    assert [(m["local_name"], m["name"], m["size_class"]) for m in device["models"]] == [
        ("llama3.2:3b", "llama3.2:3b", "small"), ("qwen3:1.7b", "qwen3:1.7b", "small"),
    ]
    assert "chicken" not in device and "hidden" not in device["models"][0]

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


async def test_removing_a_model_tells_its_connected_device_and_leaves_every_list(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    socket = await say_hello(db_session, owner, device_id, hello(SMALL))
    model_id = (await client.get(DEVICES)).json()[0]["models"][1]["id"]
    assert (await client.delete(f"/v1/bilc/models/{model_id}")).status_code == 204
    assert socket.sent == [("MODEL_REMOVE", {"name": "qwen3:1.7b"})]
    assert [m["local_name"] for m in (await client.get(DEVICES)).json()[0]["models"]] == ["llama3.2:3b"]
    assert [m["model"] for m in (await client.get(f"/v1/users/by-tag/{owner.tag}")).json()["models"]] == ["llama3.2:3b"]
    # The connection still holds the HELLO that offered it, but never plays it again.
    response = await client.post(QUEUE, json={"model_id": str(BYOM_ARENA_ID), "bilc_model_id": model_id})
    assert response.status_code == 409 and response.json()["code"] == "BILC_OFFLINE"
    row = (await db_session.execute(
        select(BilcDeviceModel.offered, BilcDeviceModel.remove_pending).where(BilcDeviceModel.id == UUID(model_id))
    )).one()
    assert tuple(row) == (False, False)
    await db_session.commit()

    # Adding it again in BILC brings it back with its name and chicken; nobody else can remove it.
    await say_hello(db_session, owner, device_id, hello(SMALL))
    assert (await client.get(DEVICES)).json()[0]["models"][1]["id"] == model_id
    log_in(await make_user("snoop"))
    assert (await client.delete(f"/v1/bilc/models/{model_id}")).status_code == 404


async def test_an_offline_device_is_told_after_its_next_hello(client, log_in, make_user, db_session):
    owner = await make_user("owner")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello(SMALL))
    model_id = (await client.get(DEVICES)).json()[0]["models"][1]["id"]
    del app.state.bilc_connections.connections[device_id]  # offline
    assert (await client.delete(f"/v1/bilc/models/{model_id}")).status_code == 204
    assert len((await client.get(DEVICES)).json()[0]["models"]) == 1

    # Its next HELLO still offers it: it's told to remove it, and it stays off the lists.
    socket = await say_hello(db_session, owner, device_id, hello(SMALL))
    assert socket.withdrawn == {"qwen3:1.7b"}
    assert [m["local_name"] for m in (await client.get(DEVICES)).json()[0]["models"]] == ["llama3.2:3b"]
    # Once told, adding it back in BILC (a later HELLO with it) offers it again.
    await say_hello(db_session, owner, device_id, hello(SMALL))
    assert len((await client.get(DEVICES)).json()[0]["models"]) == 2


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
    assert (entry.device_id, entry.device_model, entry.elo) == (device_id, "llama3.3:70b", 1000)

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


async def test_profiles_show_each_models_record(client, log_in, make_user, db_session):
    """Wins and losses per model, from decided matches only; a model deleted before the result is
    saved is recorded as unknown instead of failing the save."""
    from datetime import UTC, datetime
    from app.models import ModelEndpoint
    from app.services.rewards import MatchReport, record_match

    owner, rival = await make_user("owner_hen"), await make_user("rival_hen")
    device_id = await paired(client, log_in, owner)
    await say_hello(db_session, owner, device_id, hello())
    device_model = await db_session.scalar(select(BilcDeviceModel).where(BilcDeviceModel.device_id == device_id))
    endpoint = ModelEndpoint(user_id=owner.id, name="Cloud hen", base_url="https://api.example.com/v1", model="m")
    gone = ModelEndpoint(user_id=rival.id, name="Gone", base_url="https://api.example.com/v1", model="m")
    db_session.add_all([endpoint, gone])
    await db_session.commit()
    gone_id = gone.id
    await db_session.delete(gone)
    await db_session.commit()

    def result(owner_model: dict, status: str, winner: str | None) -> MatchReport:
        return MatchReport(uuid4(), None, None, None, {owner.id: "pro", rival.id: "con"},
                           {"status": status, "winner": winner, "end_reason": "judged" if winner else "model_failure",
                            "reason": "Because."},
                           datetime.now(UTC), custom=True,
                           **{"endpoint_ids": {rival.id: gone_id}, **owner_model})
    for report in (
        result({"bilc_models": {owner.id: device_model.id}}, "completed", "pro"),
        result({"bilc_models": {owner.id: device_model.id}}, "forfeited", "con"),
        result({"bilc_models": {owner.id: device_model.id}}, "voided", None),
        result({"endpoint_ids": {owner.id: endpoint.id, rival.id: gone_id}}, "completed", "pro"),
    ):
        await record_match(db_session, report)

    log_in(rival)
    models = (await client.get(f"/v1/users/by-tag/{owner.tag}")).json()["models"]
    records = {m["kind"]: (m["wins"], m["losses"]) for m in models}
    assert records == {"device": (1, 1), "endpoint": (1, 0)}
