"""A custom lobby's match (PROTOCOL.md, "Custom lobbies" and "Spectators"): a player's own device
against a cloud model, on the lobby's topic, unranked, with a lobby member watching."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.engine.game_engine import GameEngine
from app.services.bilc_connections import BilcConnections
from fake_bilc import FakeBilc
from test_engine_byom import Player
from test_engine_heartbeat import JOIN
from test_engine_prompt import RecordingClient
from verdict_fixture import scored_verdict

TOPIC = SimpleNamespace(id=uuid4(), category="Custom", topic="Is a hot dog a sandwich?",
                        pro_position="For", con_position="Against")


@pytest.fixture
async def custom():
    connections = BilcConnections(record_hello=AsyncMock(), min_version="0.1.0", allow_dev=False)
    device_player, cloud_player, watcher, stranger = uuid4(), uuid4(), uuid4(), uuid4()
    device = FakeBilc(device_player)
    assert (await device.connect(connections))["type"] == "HELLO_ACK"
    match_id, cloud_model = uuid4(), uuid4()
    assert connections.reserve(device.device_id, match_id)
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(
            match_id, (device_player, cloud_player), cloud_model, bilc=connections,
            devices={device_player: device.device_id}, player_models={cloud_player: cloud_model},
            custom=True, topic_id=TOPIC.id, may_watch=lambda user_id: user_id == watcher, lobby_id=uuid4(),
        )
    engine.judge_clients = SimpleNamespace(judge=AsyncMock(return_value=scored_verdict("pro", "Sharper.")),
                                           client=SimpleNamespace(close=AsyncMock()))
    yield SimpleNamespace(engine=engine, device=device, device_player=device_player, cloud_player=cloud_player,
                          watcher=watcher, stranger=stranger, cloud_model=cloud_model)
    await device.stop()


async def play(custom, spectator: Player) -> dict[object, Player]:
    engine = custom.engine
    browsers = {custom.device_player: Player(), custom.cloud_player: Player()}
    custom.device.reply_to_turns([["Bread ", "holds it."], ["Still bread."]])

    @asynccontextmanager
    async def no_database():
        yield None

    with (
        patch("app.engine.game_engine.SessionFactory", no_database),
        patch("app.engine.game_engine.TopicRepository") as topics,
        patch("app.engine.game_engine.ArenaService") as arenas,
        patch("app.engine.game_engine.OpenAIModelClient", RecordingClient),
    ):
        topics.return_value.get_by_id = AsyncMock(return_value=TOPIC)
        arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(
            id=custom.cloud_model, api_model_id="cloud/model", display_name="Cloud model"))
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            tasks.create_task(engine.run())
            tasks.create_task(engine.handle_connection(custom.watcher, spectator))
            await spectator.messages.put(JOIN)
            for user, browser in browsers.items():
                tasks.create_task(engine.handle_connection(user, browser))
                await browser.messages.put(JOIN)
            for browser in browsers.values():
                assert (await browser.sent.get())["type"] == "SIDE_SELECTION_OPEN"
            # A spectator can't pick a side or submit a prompt.
            await spectator.messages.put({"type": "CHOOSE_SIDE", "payload": {"side": "pro"}})
            await browsers[custom.device_player].messages.put({"type": "CHOOSE_SIDE", "payload": {"side": "pro"}})
            for browser in browsers.values():
                assert (await browser.sent.get())["type"] == "MATCH_INTRO"
                assert (await browser.sent.get())["type"] == "MATCH_STATE"
            await spectator.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "Let me play"}})
            for user, browser in browsers.items():
                await browser.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": f"Strategy {user}"}})
        topics.return_value.get_by_id.assert_awaited_once_with(TOPIC.id)
        topics.return_value.get_random_active.assert_not_called()
    return browsers


async def test_a_device_meets_a_cloud_model_and_a_lobby_member_watches(custom):
    spectator = Player()
    browsers = await play(custom, spectator)
    engine = custom.engine

    assert engine.result["status"] == "completed"
    assert engine.turns["opening"] == {"pro": "Bread holds it.", "con": "Opening argument."}
    assert engine.model_names == {custom.device_player: "llama3.2:3b", custom.cloud_player: "Cloud model"}

    # The spectator saw the same match as the players, with no side of their own.
    seen = spectator.types()
    for kind in ("SIDE_SELECTION_OPEN", "MATCH_INTRO", "MATCH_STATE", "ROUND_REVEAL", "JUDGING", "MATCH_RESULT"):
        assert kind in seen
    intro = next(m["payload"] for m in spectator.history if m["type"] == "MATCH_INTRO")
    assert intro["you"] is None and intro["model_display_name"] == GameEngine.SPECTATOR_MODEL_NAME
    errors = [m["payload"]["code"] for m in spectator.history if m["type"] == "ERROR"]
    assert errors == ["FORBIDDEN", "FORBIDDEN"]
    reveals = [m["payload"] for m in spectator.history if m["type"] == "ROUND_REVEAL"]
    assert reveals == [m["payload"] for m in browsers[custom.cloud_player].history if m["type"] == "ROUND_REVEAL"]
    # Prompts never reach a spectator.
    assert "Strategy" not in str(spectator.history)

    # Everyone learns when each side's prompt is in, never what it says.
    for watcher in (spectator, *browsers.values()):
        ready = sorted(m["payload"]["side"] for m in watcher.history if m["type"] == "PLAYER_READY")
        assert ready == ["con", "pro"]
    # Each player's model is shown to both players, without anything private.
    state = next(m["payload"] for m in browsers[custom.cloud_player].history if m["type"] == "MATCH_STATE")
    models = {p["user_id"]: p["model"] for p in state["participants"]}
    assert models == {str(custom.device_player): {"kind": "device", "name": "llama3.2:3b", "model": "llama3.2:3b"},
                      str(custom.cloud_player): {"kind": "cloud", "name": "Cloud model", "model": "Cloud model"}}
    assert state["ready"] == [] and state["judge"] is None

    # Unranked (saving it is covered in tests/integration/test_custom_lobbies.py): no Elo or leagues.
    assert engine.custom
    result = next(m["payload"] for m in spectator.history if m["type"] == "MATCH_RESULT")
    assert all(p["elo_before"] is None and p["league_after"] is None for p in result["participants"])


def test_only_lobby_members_who_arent_playing_may_watch(custom):
    engine = custom.engine
    assert engine.can_watch(custom.watcher)
    assert not engine.can_watch(custom.stranger)
    assert not engine.can_watch(custom.device_player)  # players use their own socket
    engine.watchers = {uuid4(): object() for _ in range(engine.MAX_SPECTATORS)}
    assert not engine.can_watch(custom.watcher)  # full


async def test_a_spectator_who_leaves_the_lobby_is_closed(custom):
    spectator = Player()
    task = asyncio.create_task(custom.engine.handle_connection(custom.watcher, spectator))
    await spectator.messages.put(JOIN)
    await asyncio.sleep(0.01)
    assert custom.watcher in custom.engine.watching
    await custom.engine.drop_watcher(custom.watcher)
    assert spectator.closes == [4403]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert custom.watcher not in custom.engine.watchers


@pytest.mark.parametrize("error, attempts", [(ValueError, GameEngine.MODEL_ATTEMPTS), (RuntimeError, 1)])
async def test_the_hosts_endpoint_judges_and_a_failure_voids(custom, caplog, error, attempts):
    """A host's saved endpoint replaces the site's judge; if it gives no verdict, the match is void."""
    engine = custom.engine
    host, endpoint_id = custom.device_player, uuid4()
    engine.judge_endpoint = (host, endpoint_id)
    config = SimpleNamespace(name="My judge", model="judge-model")
    private_details = "Private judge details"
    judge = SimpleNamespace(judge=AsyncMock(side_effect=error(private_details)), client=SimpleNamespace(close=AsyncMock()))
    default = engine.judge_clients
    spectator = Player()
    with (patch("app.engine.game_engine.load_config", AsyncMock(return_value=config)) as load,
          patch("app.engine.game_engine.endpoint_client", return_value=judge)):
        await play(custom, spectator)
    load.assert_awaited_once_with(None, host, endpoint_id)
    default.client.close.assert_awaited_once()  # the unused site judge is closed
    assert engine.judge_clients is judge and engine.judge_info == {"name": "My judge", "model": "judge-model"}
    assert judge.judge.await_count == attempts
    judge.client.close.assert_awaited_once()
    assert (engine.result["status"], engine.result["end_reason"]) == ("voided", "judge_failure")
    assert "host's judge" in engine.result["reason"]
    assert private_details not in engine.result["reason"]
    assert private_details not in caplog.text
    state = next(m["payload"] for m in spectator.history if m["type"] == "MATCH_STATE")
    assert state["judge"] == {"name": "My judge", "model": "judge-model"}


async def test_a_deleted_judge_endpoint_voids_instead_of_using_the_sites_judge(custom):
    engine = custom.engine
    engine.judge_endpoint = (custom.device_player, uuid4())
    with patch("app.engine.game_engine.load_config", AsyncMock(return_value=None)):
        await engine.load_judge(session=None)
    with pytest.raises(ValueError):
        await engine.judge_clients.judge(None, {}, {})
    assert engine.judge_info is None
