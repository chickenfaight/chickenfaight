"""A BYOM match run by the real engine, with each player's turns on their own fake BILC device."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.engine.game_engine import GameEngine
from app.services.arena import BYOM_ARENA_ID
from app.services.bilc_connections import BilcConnections
from fake_bilc import FakeBilc
from test_engine_heartbeat import JOIN, Socket
from verdict_fixture import scored_verdict

TOPIC = SimpleNamespace(id=uuid4(), category="Cities", topic="Should transit be free?",
                        pro_position="Transit should be free.", con_position="Transit should not be free.")


class Player(Socket):
    """A browser in the match: records everything the engine sends it."""

    def __init__(self):
        super().__init__()
        self.history: list[dict] = []

    async def send_json(self, message):
        self.history.append(message)
        await super().send_json(message)

    def types(self) -> list[str]:
        return [message["type"] for message in self.history]


class Match:
    def __init__(self):
        self.connections = BilcConnections(record_hello=AsyncMock(), min_version="0.1.0", allow_dev=False)
        self.users = (uuid4(), uuid4())
        self.devices = {user: FakeBilc(user) for user in self.users}
        self.browsers = {user: Player() for user in self.users}
        self.engine: GameEngine | None = None
        self.judge = AsyncMock(return_value=scored_verdict("pro", "Sharper."))

    async def start(self, scripts: dict[str, list]) -> dict[str, list[dict]]:
        """Connect both devices, set up the engine, and script each side's device replies."""
        for device in self.devices.values():
            assert (await device.connect(self.connections))["type"] == "HELLO_ACK"
        match_id = uuid4()
        for device in self.devices.values():
            assert self.connections.reserve(device.device_id, match_id)
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(match_id, self.users, BYOM_ARENA_ID, bilc=self.connections,
                                     devices={user: device.device_id for user, device in self.devices.items()})
        self.engine.judge_clients = SimpleNamespace(judge=self.judge, client=SimpleNamespace(close=AsyncMock()))
        return {side: self.device(side).reply_to_turns(script) for side, script in scripts.items()}

    def user(self, side: str):
        return next(user for user, s in self.engine.sides.items() if s == side)

    def device(self, side: str) -> FakeBilc:
        return self.devices[self.users[0] if side == "pro" else self.users[1]]

    async def run(self):
        @asynccontextmanager
        async def no_database():
            yield None

        with (
            patch("app.engine.game_engine.SessionFactory", no_database),
            patch("app.engine.game_engine.TopicRepository") as topics,
        ):
            topics.return_value.get_random_active = AsyncMock(return_value=TOPIC)
            async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
                tasks.create_task(self.engine.run())
                for user, browser in self.browsers.items():
                    tasks.create_task(self.engine.handle_connection(user, browser))
                    await browser.messages.put(JOIN)
                for browser in self.browsers.values():
                    assert (await browser.sent.get())["type"] == "SIDE_SELECTION_OPEN"
                assert all(
                    self.connections.assignments[device.device_id].side is None
                    for device in self.devices.values()
                )
                await self.browsers[self.users[1]].messages.put({"type": "CHOOSE_SIDE", "payload": {"side": "con"}})
                for browser, side in zip(self.browsers.values(), ("pro", "con"), strict=True):
                    intro = await browser.sent.get()
                    assert intro["type"] == "MATCH_INTRO" and intro["payload"]["you"] == side
                    state = await browser.sent.get()
                    assert state["type"] == "MATCH_STATE" and state["payload"]["you"] == side
                    await browser.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": f"Strategy of {side}"}})

    def received(self, side: str) -> list[dict]:
        """The match messages the side's device got, apart from the handshake and turn requests."""
        return [m for m in self.device(side).seen if m["type"] not in ("HELLO_ACK", "TURN_REQUEST")]

    def received_types(self, side: str) -> list[str]:
        return [m["type"] for m in self.received(side)]

    async def stop(self):
        for device in self.devices.values():
            await device.stop()


@pytest.fixture
async def match():
    m = Match()
    yield m
    await m.stop()


async def test_each_turn_goes_to_its_players_device(match):
    requests = await match.start({"pro": [["Free ", "transit!"], ["Fares exclude."]],
                                  "con": [["Fares ", "fund it."], ["Free costs."]]})
    await match.run()

    for side, other in (("pro", "con"), ("con", "pro")):
        opening, response = requests[side]
        assert (opening["phase"], response["phase"]) == ("opening", "rebuttal")
        system, user = (message["content"] for message in opening["messages"])
        assert f"Your side: {side}" in system and f"Strategy of {side}" in user
        assert f"Strategy of {other}" not in system + user  # never the opponent's prompt
        # The response answers the opponent's opening, never their prompt.
        answer = response["messages"][1]["content"]
        assert ("Fares fund it." if side == "pro" else "Free transit!") in answer
        assert f"Strategy of {other}" not in answer
    # Both browsers see both sides' progress, then each round revealed whole; no text streams.
    pro_browser = match.browsers[match.user("pro")]
    assert "TURN_DELTA" not in pro_browser.types()
    assert {m["payload"]["side"] for m in pro_browser.history if m["type"] == "TURN_PROGRESS"} == {"pro", "con"}
    reveals = [m["payload"] for m in pro_browser.history if m["type"] == "ROUND_REVEAL"]
    assert [(r["phase"], r["turns"]) for r in reveals] == [
        ("opening", {"pro": "Free transit!", "con": "Fares fund it."}),
        ("rebuttal", {"pro": "Fares exclude.", "con": "Free costs."}),
    ]
    assert pro_browser.types().index("JUDGING") > pro_browser.types().index("ROUND_REVEAL")
    assert pro_browser.history[0]["payload"]["model_display_name"] == "Your model: llama3.2:3b"
    match.judge.assert_awaited_once_with(TOPIC, {"opening": "Free transit!", "response": "Fares exclude."},
                                         {"opening": "Fares fund it.", "response": "Free costs."})
    assert match.engine.result["status"] == "completed"
    for side in ("pro", "con"):
        assign, end = match.received(side)
        assert assign == {"type": "MATCH_ASSIGN", "payload": {
            "match_id": str(match.engine.match_id), "side": side, "topic": TOPIC.topic}}
        assert end == {"type": "MATCH_END", "payload": {"match_id": str(match.engine.match_id), "status": "completed"}}
        assert match.connections.status(match.device(side).device_id) == "idle"


async def test_device_error_forfeits_that_side_only(match, caplog):
    await match.start({"pro": [("ERROR", "MODEL_UNAVAILABLE")], "con": [["Fares ", "fund it."]]})
    await match.run()
    result = match.engine.result
    assert (result["status"], result["winner"], result["end_reason"]) == ("forfeited", "con", "model_failure")
    match.judge.assert_not_awaited()
    assert "local model failed" not in caplog.text  # the fake device's diagnostic
    assert "device opening turn failed: MODEL_UNAVAILABLE" in caplog.text
    assert match.received_types("pro") == ["MATCH_ASSIGN", "FORFEIT", "MATCH_END"]
    assert match.received_types("con") == ["MATCH_ASSIGN", "MATCH_END"]
    for browser in match.browsers.values():
        assert browser.types()[-1] == "MATCH_RESULT"


async def test_a_device_ignoring_the_limits_is_cut_off_without_forfeiting(match):
    requests = await match.start({"pro": [["x" * 5000, "more", "and more"], ["Fine."]],
                                  "con": [["Fares ", "fund it."], ["Free costs."]]})
    await match.run()
    assert requests["pro"][0]["max_tokens"] == 80
    assert len(match.engine.turns["opening"]["pro"]) == 160
    assert match.engine.result["status"] == "completed"
    assert match.connections.status(match.device("pro").device_id) == "idle"


async def test_over_budget_device_response_forfeits_the_turn(match, monkeypatch):
    monkeypatch.setattr("app.services.bilc_connections.MAX_TURN_DELTA_BYTES", 8)
    await match.start({"pro": [["Too much text"]], "con": [["Fares", " fund", " it."]]})
    await match.run()
    result = match.engine.result
    assert (result["status"], result["winner"], result["end_reason"]) == ("forfeited", "con", "model_failure")
    match.judge.assert_not_awaited()
    _, forfeit, end = match.received("pro")
    assert forfeit["payload"]["reason"] == "MODEL_ERROR" and end["type"] == "MATCH_END"


async def test_each_players_model_is_kept_even_if_their_device_later_drops(match):
    await match.start({"pro": [["Free ", "transit!"]]})
    con = match.device("con")
    run = asyncio.create_task(match.run())
    await asyncio.sleep(0)  # the engine has started; now con's device goes away
    await asyncio.sleep(0.05)
    con.hang_up()
    await asyncio.wait_for(run, 5)
    assert set(match.engine.model_names.values()) == {"llama3.2:3b"}
    assert set(match.engine.model_names) == set(match.users)


async def test_silent_device_times_out_and_forfeits(match):
    await match.start({"pro": [None], "con": [["Fares ", "fund it."]]})
    match.engine.FIRST_TOKEN_TIMEOUT = 0.2
    await match.run()
    assert (match.engine.result["winner"], match.engine.result["end_reason"]) == ("con", "model_failure")
    _, forfeit, end = match.received("pro")
    assert forfeit["payload"]["reason"] == "MODEL_TIMEOUT" and end["type"] == "MATCH_END"


async def test_empty_output_forfeits(match):
    await match.start({"pro": [["Free ", "transit!"]], "con": [["   "]]})
    await match.run()
    assert match.engine.result["winner"] == "pro"


async def test_offline_device_forfeits_when_its_turn_comes(match):
    await match.start({"pro": [["Free ", "transit!"]]})
    con = match.device("con")
    con.hang_up()
    await asyncio.wait_for(con.task, 1)
    await match.run()
    assert (match.engine.result["winner"], match.engine.result["status"]) == ("pro", "forfeited")


async def test_when_both_devices_fail_the_outcome_matches_the_forfeits(match):
    # The first failure ends generation and cancels the other turn, so usually one side forfeits;
    # only failures in the same step void the match. Either way, FORFEIT goes to exactly the losers.
    await match.start({"pro": [("ERROR", "MODEL_ERROR")], "con": [("ERROR", "MODEL_ERROR")]})
    await match.run()
    result = match.engine.result
    forfeited = {side for side in ("pro", "con") if "FORFEIT" in match.received_types(side)}
    if result["status"] == "voided":
        assert result["winner"] is None and forfeited == {"pro", "con"}
    else:
        assert result["status"] == "forfeited" and forfeited == {"pro", "con"} - {result["winner"]}


@pytest.mark.parametrize("stall_match_end", [False, True])
async def test_surrender_mid_turn_cleans_up_devices(match, stall_match_end):
    await match.start({"pro": [None], "con": [None]})
    device = match.device("con")
    send_json = device.send_json

    async def stall(message):
        if message["type"] == "MATCH_END":
            await asyncio.Event().wait()
        await send_json(message)

    if stall_match_end:
        match.connections.MATCH_END_SEND_TIMEOUT = 0.02
        device.send_json = stall
    connections = {side: match.connections.connections[match.device(side).device_id] for side in ("pro", "con")}
    async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
        tasks.create_task(match.run())
        await asyncio.gather(*(device.replier for device in match.devices.values()))
        assert all(connection.turns for connection in connections.values())
        await match.browsers[match.user("con")].messages.put({"type": "RESIGN", "payload": {}})
    assert match.engine.result["status"] == "forfeited" and match.engine.rated_surrender
    match.judge.assert_not_awaited()
    for side in ("pro", "con"):
        assert not connections[side].turns
        if stall_match_end and side == "con":
            assert device.close_code == 1011
            assert match.connections.status(device.device_id) == "offline"
            continue
        end = match.received(side)[-1]
        assert end == {"type": "MATCH_END", "payload": {"match_id": str(match.engine.match_id), "status": "forfeited"}}
        assert match.connections.status(match.device(side).device_id) == "idle"
