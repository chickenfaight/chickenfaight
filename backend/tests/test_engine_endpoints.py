"""A BYOM match where one player plays with a BILC device and the other with a saved endpoint (BYOK)."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.engine.game_engine import GameEngine
from app.inference.endpoint_client import EndpointConfig
from app.services.arena import BYOM_ARENA_ID
from test_engine_byom import Match

CONFIG = EndpointConfig("My Llama", "https://api.example.com/v1", "llama-3.1-70b", "sk-secret")


class FakeEndpoint:
    def __init__(self, deltas, failure=None):
        self.deltas = deltas
        self.failure = failure
        self.requests = []
        self.client = SimpleNamespace(close=AsyncMock())

    async def stream(self, messages, max_tokens=200, **kwargs):
        self.requests.append(messages)
        for delta in self.deltas:
            yield delta
        if self.failure is not None:
            raise self.failure


class MixedMatch(Match):
    """users[0] (pro) keeps their BILC device; users[1] (con) plays with a saved endpoint."""

    def __init__(self, config, deltas, failure=None):
        super().__init__()
        del self.devices[self.users[1]]  # con has no device
        self.config = config
        self.endpoint = FakeEndpoint(deltas, failure)
        self.endpoint_id = uuid4()

    async def start(self, scripts):
        pro_device = self.devices[self.users[0]]
        assert (await pro_device.connect(self.connections))["type"] == "HELLO_ACK"
        match_id = uuid4()
        assert self.connections.reserve(pro_device.device_id, match_id)
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(match_id, self.users, BYOM_ARENA_ID, bilc=self.connections,
                                     devices={self.users[0]: pro_device.device_id},
                                     endpoints={self.users[1]: self.endpoint_id})
        self.engine.judge_clients = SimpleNamespace(judge=self.judge, client=SimpleNamespace(close=AsyncMock()))
        return {"pro": pro_device.reply_to_turns(scripts["pro"])}

    async def run(self):
        loaded = AsyncMock(return_value=self.config)
        with (patch("app.engine.game_engine.load_config", loaded),
              patch("app.engine.game_engine.endpoint_client", return_value=self.endpoint)):
            await super().run()
        if self.config is not None:
            loaded.assert_awaited_once_with(None, self.users[1], self.endpoint_id)


async def play(config, deltas, failure=None):
    match = MixedMatch(config, deltas, failure)
    try:
        await match.start({"pro": [["Free ", "transit!"], ["Fares exclude."]]})
        await match.run()
    finally:
        await match.stop()
    return match


async def test_a_saved_endpoint_plays_against_a_device():
    match = await play(CONFIG, ["Fares ", "fund it."])
    assert match.engine.result["status"] == "completed"
    match.judge.assert_awaited_once()
    opening, response = match.endpoint.requests  # both rounds
    assert "Your side: con" in opening[0]["content"] and "Strategy of con" in opening[1]["content"]
    assert "Strategy of pro" not in opening[0]["content"] + opening[1]["content"]
    assert "Free transit!" in response[1]["content"]  # it answers the device's opening
    con_browser = match.browsers[match.users[1]]
    assert con_browser.history[0]["payload"]["model_display_name"] == "Your model: My Llama"
    assert match.engine.model_names[match.users[1]] == "llama-3.1-70b"
    assert match.engine.report is None or match.engine.report.model_id is None
    match.endpoint.client.close.assert_awaited()
    assert match.devices[match.users[0]].device_id not in match.connections.assignments  # freed


@pytest.mark.parametrize("config, deltas", [(None, ["unused"]), (CONFIG, ["   "]), (CONFIG, [object()])])
async def test_a_missing_or_invalid_endpoint_turn_forfeits_its_side(config, deltas):
    match = await play(config, deltas)
    result = match.engine.result
    assert (result["status"], result["winner"], result["end_reason"]) == ("forfeited", "pro", "model_failure")
    match.judge.assert_not_awaited()
    # Only the device player is told about the match ending; the endpoint has nothing to forfeit.
    assert match.received_types("pro") == ["MATCH_ASSIGN", "MATCH_END"]


async def test_unexpected_endpoint_error_voids_match_once(caplog):
    message = "Private exception details"
    match = await play(CONFIG, ["Partial opening."], RuntimeError(message))

    result = match.engine.result
    assert (result["status"], result["winner"], result["end_reason"]) == ("voided", None, "model_failure")
    assert all(turn["side"] != "con" for turn in result["turns"])
    for browser in match.browsers.values():
        results = [event["payload"] for event in browser.history if event["type"] == "MATCH_RESULT"]
        assert len(results) == 1 and results[0]["status"] == "voided"
        assert message not in results[0]["reason"]
    match.judge.assert_not_awaited()
    match.endpoint.client.close.assert_awaited_once()
    assert match.devices[match.users[0]].device_id not in match.connections.assignments
    assert message not in caplog.text
