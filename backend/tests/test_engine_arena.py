import pytest
import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.engine.game_engine import GameEngine, ModelFailure, PromptDeadlineExpired, ConnectionActivity
from app.services.exceptions import ArenaNotFoundError
from test_engine_heartbeat import Socket
from test_engine_prompt import RecordingClient
from verdict_fixture import scored_verdict


class ArenaEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.players = (uuid4(), uuid4())
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(uuid4(), self.players, uuid4())
        self.engine.model_display_name = "Test model"
        self.engine.assign_sides(self.players[0])
        self.engine.topic = SimpleNamespace(
            category="Cities", topic="Should transit be free?",
            pro_position="Transit should be free.", con_position="Transit should not be free.",
        )
        self.engine.prompt_deadline = datetime.now(timezone.utc) + timedelta(seconds=120)

    async def test_initial_state_supplies_same_deadline_and_complete_positions(self):
        for player in self.players:
            self.engine.connections[player] = SimpleNamespace(send_json=AsyncMock())
        self.engine.joined.update(self.players)
        await self.engine.broadcast_initial_game_state()
        for player, socket in self.engine.connections.items():
            state = socket.send_json.call_args.args[0]["payload"]
            self.assertEqual(state["deadline"], self.engine.prompt_deadline.isoformat())
            self.assertEqual(state["you"], self.engine.sides[player])
            self.assertEqual(state["topic"]["pro_position"], "Transit should be free.")
            self.assertEqual(state["model_display_name"], "Test model")

    async def test_both_players_see_progress_but_never_the_text(self):
        player, opponent = self.players
        own, other = AsyncMock(), AsyncMock()
        self.engine.connections = {player: SimpleNamespace(send_json=own), opponent: SimpleNamespace(send_json=other)}
        self.engine.model_clients[player] = RecordingClient()
        self.engine.prompts[player] = "A private strategy."
        self.engine.prompt_received[player].set()
        await self.engine.generate_turn(player, "opening")
        for socket in (own, other):
            messages = [call.args[0] for call in socket.call_args_list]
            self.assertEqual({message["type"] for message in messages}, {"TURN_PROGRESS"})
            self.assertEqual(messages[-1]["payload"], {"side": "pro", "phase": "opening", "chars": 17, "done": True})
            self.assertNotIn("argument", str(messages))

    async def test_a_round_is_revealed_to_both_with_the_end_of_its_pause(self):
        self.engine.TYPE_CHARS_PER_SECOND, self.engine.SPEAKER_GAP_SECONDS, self.engine.PAUSE_SECONDS = 25, 0.6, 5
        for player in self.players:
            self.engine.connections[player] = SimpleNamespace(send_json=AsyncMock())
        self.engine.turns["opening"] = {"pro": "Pro says.", "con": ""}
        before = datetime.now(timezone.utc)
        await self.engine.reveal("opening")
        for socket in self.engine.connections.values():
            reveal = socket.send_json.call_args.args[0]
            self.assertEqual(reveal["type"], "ROUND_REVEAL")
            self.assertEqual(reveal["payload"]["turns"], {"pro": "Pro says.", "con": ""})
            self.assertEqual(reveal["payload"]["phase"], "opening")
        # 9 + 11 ("No message.") characters at 25 a second, the gap between speakers, then the pause.
        wait = (datetime.fromisoformat(reveal["payload"]["deadline"]) - before).total_seconds()
        self.assertAlmostEqual(wait, 20 / 25 + 0.6 + 5, delta=0.2)

    async def test_the_next_reveal_waits_for_the_pause(self):
        self.engine.TYPE_CHARS_PER_SECOND, self.engine.PAUSE_SECONDS = 1e9, 0.05
        for player in self.players:
            self.engine.connections[player] = SimpleNamespace(send_json=AsyncMock())
        await self.engine.reveal("opening")
        response = asyncio.create_task(self.engine.reveal("rebuttal"))
        await asyncio.sleep(0.01)
        self.assertFalse(response.done())
        await asyncio.wait_for(response, 1)

    async def test_result_shares_arguments_but_never_prompts(self):
        for phase, (pro, con) in {"opening": ("Pro opens.", "Con opens."), "rebuttal": ("Pro answers.", "Con answers.")}.items():
            self.engine.turns[phase] = {"pro": pro, "con": con}
            self.engine.completed_turns.update({(phase, "pro"), (phase, "con")})
        self.engine.prompts = {self.players[0]: "PRIVATE PRO", self.players[1]: "PRIVATE CON"}
        self.engine.verdict = scored_verdict("con", "More persuasive.")
        for player in self.players:
            self.engine.connections[player] = SimpleNamespace(send_json=AsyncMock())
        await self.engine.broadcast_verdict()
        for socket in self.engine.connections.values():
            result = socket.send_json.call_args.args[0]["payload"]
            self.assertEqual(result["turns"], [
                {"side": "pro", "phase": "opening", "content": "Pro opens."},
                {"side": "con", "phase": "opening", "content": "Con opens."},
                {"side": "pro", "phase": "rebuttal", "content": "Pro answers."},
                {"side": "con", "phase": "rebuttal", "content": "Con answers."},
            ])
            self.assertEqual(result["winner"], "con")
            self.assertEqual(result["scorecard"], self.engine.verdict.scorecard.model_dump())
            self.assertNotIn("PRIVATE", str(result))

    async def test_first_prompt_updates_the_pending_deadline_and_rejoin_state(self):
        for remaining in (120, 30):
            with self.subTest(remaining=remaining):
                self.setUp()
                player, opponent = self.players
                self.engine.prompt_deadline = original = datetime.now(timezone.utc) + timedelta(seconds=remaining)
                first, other = Socket(), Socket()
                self.engine.connections.update({player: first, opponent: other})
                self.engine.joined.update(self.players)
                reader = asyncio.create_task(self.engine.receive_messages(player, first, ConnectionActivity()))
                waiting = asyncio.create_task(self.engine.generate_turn(opponent, "opening"))
                try:
                    await asyncio.sleep(0)
                    timeout = self.engine.prompt_timeouts[opponent]
                    original_timeout = timeout.when()
                    await first.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": " "}})
                    error = await asyncio.wait_for(first.sent.get(), 1)
                    self.assertEqual(error["type"], "ERROR")
                    self.assertEqual(self.engine.prompt_deadline, original)
                    self.assertTrue(other.sent.empty())

                    before = datetime.now(timezone.utc)
                    await first.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "Private draft"}})
                    ready = await asyncio.wait_for(other.sent.get(), 1)
                    deadline = self.engine.prompt_deadline
                    self.assertEqual(ready, {
                        "type": "PLAYER_READY", "payload": {"side": self.engine.sides[player], "deadline": deadline.isoformat()},
                    })
                    if remaining > 60:
                        self.assertGreaterEqual(deadline, before + timedelta(seconds=60))
                        self.assertLessEqual(deadline, datetime.now(timezone.utc) + timedelta(seconds=60))
                        self.assertLess(timeout.when(), original_timeout)
                    else:
                        self.assertEqual(deadline, original)
                        self.assertEqual(timeout.when(), original_timeout)

                    rejoined = Socket()
                    self.engine.connections[opponent] = rejoined
                    self.engine.joined.discard(opponent)
                    await self.engine.acknowledge_join(opponent, rejoined)
                    state = rejoined.sent.get_nowait()["payload"]
                    self.assertEqual(state["deadline"], deadline.isoformat())
                    self.assertEqual(state["ready"], [self.engine.sides[player]])
                finally:
                    reader.cancel()
                    waiting.cancel()
                    await asyncio.gather(reader, waiting, return_exceptions=True)

    async def test_shortened_deadline_stops_an_opening_wait(self):
        player, opponent = self.players
        self.engine.OPPONENT_READY_WINDOW_SECONDS = 0
        socket = Socket()
        self.engine.connections[player] = socket
        self.engine.joined.add(player)
        reader = asyncio.create_task(self.engine.receive_messages(player, socket, ConnectionActivity()))
        waiting = asyncio.create_task(self.engine.generate_turn(opponent, "opening"))
        try:
            await asyncio.sleep(0)
            await socket.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "Accepted"}})
            with self.assertRaises(PromptDeadlineExpired):
                await asyncio.wait_for(waiting, 1)
        finally:
            reader.cancel()
            waiting.cancel()
            await asyncio.gather(reader, waiting, return_exceptions=True)

    async def test_expired_prompt_does_not_start_inference(self):
        self.engine.prompt_deadline = datetime.now(timezone.utc) - timedelta(seconds=1)
        with self.assertRaises(PromptDeadlineExpired):
            await self.engine.generate_turn(self.players[0], "opening")

    async def test_late_submission_is_rejected_by_server(self):
        self.engine.prompt_deadline = datetime.now(timezone.utc) - timedelta(seconds=1)
        socket = Socket()
        self.engine.connections[self.players[0]] = socket
        self.engine.joined.add(self.players[0])
        reader = asyncio.create_task(self.engine.receive_messages(self.players[0], socket, ConnectionActivity()))
        try:
            await socket.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "Too late"}})
            message = await asyncio.wait_for(socket.sent.get(), 1)
            self.assertEqual(message["payload"]["code"], "PROMPT_DEADLINE_PASSED")
            self.assertFalse(self.engine.prompts)
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    async def test_deadline_outcomes_skip_judge(self):
        for submits in (False, True):
            with self.subTest(submits=submits):
                self.setUp()
                self.engine.PROMPT_WINDOW_SECONDS = 0.01
                self.engine.joined.update(self.players)
                self.engine.connections.update({player: SimpleNamespace(send_json=AsyncMock()) for player in self.players})
                self.engine.judge_clients = SimpleNamespace(judge=AsyncMock(), client=SimpleNamespace(close=AsyncMock()))
                if submits:
                    player = self.players[0]
                    self.engine.prompts[player] = "Accepted strategy"
                    self.engine.prompt_received[player].set()
                    self.engine.model_clients[player] = RecordingClient()
                with (
                    patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
                    patch("app.engine.game_engine.ArenaService") as arenas,
                    patch("app.engine.game_engine.TopicRepository") as repo,
                    patch("app.engine.game_engine.OpenAIModelClient", RecordingClient),
                    patch.object(self.engine, "broadcast_result", new=AsyncMock()) as result,
                ):
                    arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(
                        api_model_id="test-model", display_name="Test model",
                    ))
                    repo.return_value.get_random_active = AsyncMock(return_value=self.engine.topic)
                    await self.engine.run()
                payload = result.call_args.args[0]
                self.assertEqual(payload["winner"], "pro" if submits else None)
                self.assertEqual(payload["status"], "forfeited" if submits else "voided")
                self.engine.judge_clients.judge.assert_not_awaited()

    async def test_selected_uuid_resolves_to_exact_api_id_and_broadcast_name(self):
        api_model_id = "nvidia/nemotron-3-super-120b-a12b:free"
        display_name = "NVIDIA Nemotron 3 Super"
        session_context = AsyncMock()
        clients = []

        class SelectedClient(RecordingClient):
            def __init__(inner, model):
                # No session is held while constructing or using the inference client.
                session_context.__aexit__.assert_awaited_once()
                super().__init__(model)
                clients.append(inner)

        self.engine.joined.update(self.players)
        for player in self.players:
            self.engine.connections[player] = SimpleNamespace(send_json=AsyncMock())
            self.engine.prompts[player] = "A private strategy"
            self.engine.prompt_received[player].set()
        self.engine.judge_clients = SimpleNamespace(
            judge=AsyncMock(return_value=scored_verdict("pro", "More persuasive.")),
            client=SimpleNamespace(close=AsyncMock()),
        )
        with (
            patch("app.engine.game_engine.SessionFactory", return_value=session_context),
            patch("app.engine.game_engine.ArenaService") as arenas,
            patch("app.engine.game_engine.TopicRepository") as topics,
            patch("app.engine.game_engine.OpenAIModelClient", SelectedClient),
        ):
            arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(
                api_model_id=api_model_id, display_name=display_name,
            ))
            topics.return_value.get_random_active = AsyncMock(return_value=self.engine.topic)
            await self.engine.run()
            arenas.return_value.get_active.assert_awaited_once_with(self.engine.model_id)

        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].model, api_model_id)
        self.assertEqual(len(clients[0].calls), 4)  # both sides' openings and responses
        judged = self.engine.judge_clients.judge.await_args.args
        self.assertEqual(judged[1], {"opening": "Opening argument.", "response": "Opening argument."})
        for player, socket in self.engine.connections.items():
            messages = [call.args[0] for call in socket.send_json.call_args_list]
            state = next(message["payload"] for message in messages if message["type"] == "MATCH_STATE")
            self.assertEqual(state["model_display_name"], display_name)
            self.assertIs(self.engine.model_clients[player], clients[0])
        clients[0].client.close.assert_awaited_once()
        self.engine.judge_clients.client.close.assert_awaited_once()

    async def test_missing_or_inactive_model_stops_before_argument_inference(self):
        self.engine.judge_clients = SimpleNamespace(client=SimpleNamespace(close=AsyncMock()))
        with (
            patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
            patch("app.engine.game_engine.ArenaService") as arenas,
            patch("app.engine.game_engine.OpenAIModelClient") as client,
        ):
            arenas.return_value.get_active = AsyncMock(side_effect=ArenaNotFoundError())
            with self.assertRaises(ArenaNotFoundError):
                await self.engine.run()
            client.assert_not_called()
        self.assertTrue(self.engine.finished.is_set())
        self.engine.judge_clients.client.close.assert_awaited_once()


class ScriptedClient:
    """Each `stream` call plays the next script: a list of deltas, optionally ending in an exception."""

    def __init__(self, *scripts):
        self.scripts = list(scripts)
        self.calls = 0

    async def stream(self, messages, max_tokens=400, **kwargs):
        script = self.scripts[self.calls]
        self.calls += 1
        for step in script:
            if isinstance(step, BaseException):
                raise step
            if step == "hang":
                await asyncio.sleep(10)
            yield step



async def test_a_failed_cloud_turn_waits_before_retrying(monkeypatch):
    # conftest removes the delay for speed; put it back to see the engine use it.
    monkeypatch.setattr(GameEngine, "RETRY_DELAY", 3)
    player = uuid4()
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(uuid4(), (player, uuid4()), uuid4())
    engine.sides = {player: "pro", engine.players[1]: "con"}
    engine.topic = SimpleNamespace(topic="T", pro_position="P", con_position="C")
    engine.prompts = {player: "Strategy"}
    engine.model_clients[player] = ScriptedClient([ValueError("rate limited")], ["Second try."])
    with patch("app.engine.game_engine.asyncio.sleep", new=AsyncMock()) as sleep:
        await engine.generate_cloud_turn(player, "opening")
    sleep.assert_awaited_once_with(3)
    assert engine.turns["opening"]["pro"] == "Second try."


async def test_the_result_is_saved_before_players_are_told():
    players = (uuid4(), uuid4())
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(uuid4(), players, uuid4())
    events = []

    async def save():
        events.append("saved")

    async def told(message):
        events.append(message["type"])

    engine.connections[players[0]] = SimpleNamespace(send_json=told)
    with patch.object(engine, "report_game", side_effect=save):
        await engine.broadcast_result({"winner": "pro", "reason": "x", "status": "completed", "end_reason": "judged"})
    assert events == ["saved", "MATCH_RESULT"]


class ArgumentLimitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.player = uuid4()
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(uuid4(), (self.player, uuid4()), uuid4())
        self.engine.sides = {self.player: "pro", self.engine.players[1]: "con"}
        self.engine.topic = SimpleNamespace(topic="T", pro_position="P", con_position="C")
        self.engine.prompts = {self.player: "Strategy"}
        self.engine.prompt_received[self.player].set()
        self.socket = SimpleNamespace(send_json=AsyncMock())
        self.engine.connections[self.player] = self.socket

    def sent(self, kind):
        return [call.args[0]["payload"] for call in self.socket.send_json.await_args_list if call.args[0]["type"] == kind]

    async def test_limits_are_80_tokens_and_160_characters(self):
        self.assertEqual((self.engine.MAX_TOKENS, self.engine.MAX_TURN_CHARS), (80, 160))
        calls = []

        async def stream(messages, max_tokens, **kwargs):
            calls.append((messages, max_tokens, kwargs))
            yield "Fine."

        self.engine.model_clients[self.player] = SimpleNamespace(stream=stream)
        await self.engine.generate_turn(self.player, "opening")
        messages, max_tokens, kwargs = calls[0]
        self.assertEqual((max_tokens, kwargs), (80, {"phase": "opening"}))
        self.assertIn("at most 160 characters", messages[0]["content"])

    async def test_output_at_the_limit_is_untouched(self):
        self.engine.model_clients[self.player] = ScriptedClient(["x" * 159, "y"])
        await self.engine.generate_turn(self.player, "opening")
        self.assertEqual(self.engine.turns["opening"]["pro"], "x" * 159 + "y")
        self.assertEqual(self.engine.truncated, set())

    async def test_over_length_output_is_trimmed_and_the_turn_still_succeeds(self):
        client = ScriptedClient(["Free transit gets every worker to their job. ", "y" * 200, "never read", "hang"])
        self.engine.model_clients[self.player] = client
        await asyncio.wait_for(self.engine.generate_turn(self.player, "opening"), 2)
        self.assertEqual(self.engine.turns["opening"]["pro"], "Free transit gets every worker to their job.")
        self.assertEqual(self.engine.truncated, {"pro:opening"})
        progress = self.sent("TURN_PROGRESS")
        self.assertTrue(all(p["chars"] <= 160 for p in progress))
        self.assertTrue(progress[-1]["done"])
        self.assertEqual(client.calls, 1)  # not a failure, so no retry

    async def test_one_huge_delta_is_cut(self):
        self.engine.model_clients[self.player] = ScriptedClient(["z" * 100_000])
        await self.engine.generate_turn(self.player, "opening")
        self.assertEqual(len(self.engine.turns["opening"]["pro"]), 160)


class ModelFailureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.players = (uuid4(), uuid4())
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(uuid4(), self.players, uuid4())
        self.engine.assign_sides(self.players[0])
        self.engine.topic = SimpleNamespace(
            category="Cities", topic="Should transit be free?",
            pro_position="Transit should be free.", con_position="Transit should not be free.",
        )
        self.engine.api_model_id = "test-model"
        self.engine.model_display_name = "Test model"
        self.player = self.players[0]
        self.socket = SimpleNamespace(send_json=AsyncMock())
        self.engine.connections[self.player] = self.socket
        self.engine.prompts[self.player] = "A private strategy."
        self.engine.prompt_received[self.player].set()

    def sent_types(self):
        return [call.args[0]["type"] for call in self.socket.send_json.call_args_list]

    async def test_failed_turn_is_retried_once(self):
        diagnostic = "test-only turn diagnostic"
        client = ScriptedClient([TimeoutError(diagnostic)], ["Retried ", "argument."])
        self.engine.model_clients[self.player] = client
        with self.assertLogs("app.engine.game_engine", "WARNING") as captured:
            await self.engine.generate_turn(self.player, "opening")
        [warning] = captured.output
        self.assertNotIn(diagnostic, warning)
        self.assertIn("TimeoutError", warning)
        self.assertEqual(client.calls, 2)
        self.assertEqual(self.engine.turns["opening"]["pro"], "Retried argument.")
        self.assertEqual(set(self.sent_types()), {"TURN_PROGRESS"})

    async def test_turn_failing_twice_is_a_model_failure(self):
        self.engine.model_clients[self.player] = ScriptedClient([ValueError()], [ValueError()])
        with self.assertRaises(ModelFailure):
            await self.engine.generate_turn(self.player, "opening")
        done = [call.args[0]["payload"]["done"] for call in self.socket.send_json.call_args_list]
        self.assertNotIn(True, done)

    async def test_turn_failing_after_streaming_is_retried_from_scratch(self):
        # Nobody has seen the text, so a half-written turn simply starts over.
        client = ScriptedClient(["Partial ", TimeoutError()], ["Whole argument."])
        self.engine.model_clients[self.player] = client
        await self.engine.generate_turn(self.player, "opening")
        self.assertEqual((client.calls, self.engine.turns["opening"]["pro"]), (2, "Whole argument."))

    async def test_first_token_timeout(self):
        self.engine.FIRST_TOKEN_TIMEOUT = 0.01
        self.engine.model_clients[self.player] = ScriptedClient(["hang"], ["hang"])
        with self.assertRaises(ModelFailure):
            await self.engine.generate_turn(self.player, "opening")

    async def test_total_turn_timeout(self):
        self.engine.TURN_TIMEOUT = 0.05
        self.engine.model_clients[self.player] = ScriptedClient(["Started", "hang"], ["Again", "hang"])
        with self.assertRaises(ModelFailure):
            await self.engine.generate_turn(self.player, "opening")

    async def run_engine(self, judge):
        self.engine.joined.update(self.players)
        self.engine.connections[self.players[1]] = SimpleNamespace(send_json=AsyncMock())
        self.engine.judge_clients = SimpleNamespace(judge=judge, client=SimpleNamespace(close=AsyncMock()))
        with (
            patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
            patch("app.engine.game_engine.TopicRepository") as repo,
            patch("app.engine.game_engine.ArenaService") as arenas,
            patch("app.engine.game_engine.OpenAIModelClient", RecordingClient),
            patch.object(self.engine, "broadcast_initial_game_state", new=AsyncMock()),
            patch.object(self.engine, "broadcast_result", new=AsyncMock()) as result,
        ):
            arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(
                api_model_id="test-model", display_name="Test model",
            ))
            repo.return_value.get_random_active = AsyncMock(return_value=self.engine.topic)
            await self.engine.run()
        return result

    async def test_model_failure_voids_match_without_judging(self):
        judge = AsyncMock()

        async def fail(player, phase):
            raise ModelFailure("pro")

        with patch.object(self.engine, "generate_turn", side_effect=fail):
            result = await self.run_engine(judge)
        payload = result.call_args.args[0]
        self.assertEqual((payload["winner"], payload["status"], payload["end_reason"]), (None, "voided", "model_failure"))
        judge.assert_not_awaited()

    async def test_judge_is_retried_once(self):
        verdict = scored_verdict("pro", "Clearer.")
        diagnostic = "test-only judge diagnostic"
        judge = AsyncMock(side_effect=[ValueError(diagnostic), verdict])
        with (
            patch.object(self.engine, "generate_turn", new=AsyncMock()),
            self.assertLogs("app.engine.game_engine", "WARNING") as captured,
        ):
            result = await self.run_engine(judge)
        [warning] = captured.output
        self.assertNotIn(diagnostic, warning)
        self.assertIn("ValueError", warning)
        self.assertEqual(judge.await_count, 2)
        payload = result.call_args.args[0]
        self.assertEqual((payload["winner"], payload["end_reason"]), ("pro", "judged"))
        self.assertEqual(payload["scorecard"], verdict.scorecard.model_dump())

    async def test_judge_failing_twice_voids_match(self):
        judge = AsyncMock(side_effect=[TimeoutError(), ValueError()])
        with patch.object(self.engine, "generate_turn", new=AsyncMock()):
            result = await self.run_engine(judge)
        payload = result.call_args.args[0]
        self.assertEqual((payload["winner"], payload["status"], payload["end_reason"]), (None, "voided", "judge_failure"))
        self.assertNotIn("scorecard", payload)

    async def test_empty_turn_is_retried(self):
        client = ScriptedClient([], ["Real ", "argument."])
        self.engine.model_clients[self.player] = client
        await self.engine.generate_turn(self.player, "opening")
        self.assertEqual(client.calls, 2)
        self.assertEqual(self.engine.turns["opening"]["pro"], "Real argument.")

    async def test_whitespace_turn_is_retried_without_keeping_it(self):
        client = ScriptedClient(["  \n"], ["Real argument."])
        self.engine.model_clients[self.player] = client
        await self.engine.generate_turn(self.player, "opening")
        self.assertEqual(self.engine.turns["opening"]["pro"], "Real argument.")

    async def test_empty_twice_is_a_model_failure(self):
        self.engine.model_clients[self.player] = ScriptedClient([], [])
        with self.assertRaises(ModelFailure):
            await self.engine.generate_turn(self.player, "opening")



class ResignTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.players = (uuid4(), uuid4())
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(uuid4(), self.players, uuid4())
        self.engine.sides = dict(zip(self.players, ("pro", "con")))
        self.topic = SimpleNamespace(
            category="Cities", topic="Should transit be free?",
            pro_position="Transit should be free.", con_position="Transit should not be free.",
        )
        self.engine.judge_clients = SimpleNamespace(judge=AsyncMock(), client=SimpleNamespace(close=AsyncMock()))
        self.sockets = {player: Socket() for player in self.players}

    async def resign(self, player):
        reader = asyncio.create_task(self.engine.receive_messages(player, self.sockets[player], ConnectionActivity()))
        await self.sockets[player].messages.put({"type": "RESIGN", "payload": {}})
        await asyncio.sleep(0.01)
        reader.cancel()

    async def run_with(self, during_play):
        """Run the engine with `play` replaced by `during_play`, which runs until resigned or done."""
        for player in self.players:
            self.engine.connections[player] = self.sockets[player]
        self.engine.joined.update(self.players)
        with (
            patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
            patch("app.engine.game_engine.TopicRepository") as repo,
            patch("app.engine.game_engine.ArenaService") as arenas,
            patch.object(self.engine, "play", side_effect=during_play),
        ):
            arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(
                api_model_id="test-model", display_name="Test model",
            ))
            repo.return_value.get_random_active = AsyncMock(return_value=self.topic)
            await self.engine.run()

    async def results(self, player):
        sent = []
        while not self.sockets[player].sent.empty():
            sent.append(await self.sockets[player].sent.get())
        return [message["payload"] for message in sent if message["type"] == "MATCH_RESULT"]

    async def test_resign_mid_match_forfeits_and_stops_play(self):
        resigner, opponent = self.players
        stopped = asyncio.Event()

        async def during_play():
            try:
                await self.resign(resigner)
                await asyncio.sleep(10)  # e.g. a long model turn or the judge call
            except asyncio.CancelledError:
                stopped.set()
                raise

        await asyncio.wait_for(self.run_with(during_play), 1)
        self.assertTrue(stopped.is_set())
        for player in self.players:
            [result] = await self.results(player)
            self.assertEqual(
                (result["winner"], result["status"], result["end_reason"]),
                ("con", "forfeited", "resigned"),
            )
        self.assertTrue(self.engine.finished.is_set())

    async def test_resign_after_result_is_ignored(self):
        async def during_play():
            await self.engine.broadcast_result({"winner": "pro", "reason": "Judged.", "status": "completed", "end_reason": "judged"})
            await self.resign(self.players[0])

        await self.run_with(during_play)
        [result] = await self.results(self.players[1])
        self.assertEqual(result["end_reason"], "judged")
        self.assertFalse(self.engine.resigned.is_set())

    async def test_later_outcome_cannot_replace_a_resignation(self):
        async def during_play():
            await self.resign(self.players[1])
            # play would normally be cancelled here; even if it gets further, its result is ignored.
            await self.engine.broadcast_result({"winner": "con", "reason": "Judged.", "status": "completed", "end_reason": "judged"})

        await self.run_with(during_play)
        results = await self.results(self.players[0])
        self.assertEqual([result["end_reason"] for result in results], ["resigned"])
        self.assertEqual(results[0]["winner"], "pro")



class DailyChallengeEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from datetime import date
        self.players = (uuid4(), uuid4())
        self.day = date(2026, 10, 8)
        with patch("app.engine.game_engine.OpenAIModelClient"):
            self.engine = GameEngine(uuid4(), self.players, uuid4(), challenge_day=self.day)
        self.engine.sides = dict(zip(self.players, ("pro", "con")))

    async def test_prompts_breaking_the_twist_are_rejected(self):
        from app.engine.game_engine import ConnectionActivity
        from app.services.challenge import Twist
        self.engine.twist = Twist("Short", "10 characters max.", max_chars=10)
        player = self.players[0]
        socket = Socket()
        self.engine.connections[player] = socket
        self.engine.joined.add(player)
        self.engine.prompt_deadline = datetime.now(timezone.utc) + timedelta(seconds=120)
        reader = asyncio.create_task(self.engine.receive_messages(player, socket, ConnectionActivity()))
        await socket.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "far too long a strategy"}})
        await socket.messages.put({"type": "SUBMIT_PROMPT", "payload": {"prompt": "short"}})
        await asyncio.sleep(0.01)
        reader.cancel()
        error = await socket.sent.get()
        assert error["payload"]["code"] == "PROMPT_BREAKS_CHALLENGE"
        assert self.engine.prompts[player] == "short"

    async def test_state_announces_the_twist(self):
        self.engine.topic = SimpleNamespace(id=uuid4(), category="Food", topic="Hot dog?", pro_position="Yes.", con_position="No.")
        self.engine.model_display_name = "Test model"
        socket = SimpleNamespace(send_json=AsyncMock())
        self.engine.connections[self.players[0]] = socket
        self.engine.joined.add(self.players[0])
        await self.engine.broadcast_initial_game_state()
        challenge = socket.send_json.call_args.args[0]["payload"]["challenge"]
        assert challenge["title"] == self.engine.twist.title

    async def test_daily_match_uses_todays_topic(self):
        topic = SimpleNamespace(id=uuid4())
        with (
            patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
            patch("app.engine.game_engine.ArenaService") as arenas,
            patch("app.engine.game_engine.topic_for", new=AsyncMock(return_value=topic)) as daily,
            patch.object(self.engine, "play", new=AsyncMock()),
        ):
            arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(api_model_id="m", display_name="M"))
            self.engine.judge_clients = SimpleNamespace(client=SimpleNamespace(close=AsyncMock()))
            await self.engine.run()
        daily.assert_awaited_once()
        assert daily.await_args.args[1] == self.day
        assert self.engine.topic is topic


@pytest.mark.records_matches
async def test_report_game_records_once():
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(uuid4(), (uuid4(), uuid4()), uuid4())
    engine.decide({"status": "voided", "winner": None, "end_reason": "model_failure", "reason": "x"})
    with (
        patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
        patch("app.engine.game_engine.record_match", new=AsyncMock()) as record,
    ):
        await engine.report_game()
        await engine.report_game()
    record.assert_awaited_once()
    assert record.await_args.args[1].match_id == engine.match_id


@pytest.mark.records_matches
@pytest.mark.parametrize("byom", [False, True])
async def test_report_names_the_model_except_in_byom(byom):
    # The BYOM arena's ID isn't a `models` row, so recording it would violate the foreign key.
    players = (uuid4(), uuid4())
    devices = {player: uuid4() for player in players} if byom else None
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(uuid4(), players, uuid4(), devices=devices, bilc=AsyncMock())
    engine.decide({"status": "voided", "winner": None, "end_reason": "judge_failure", "reason": "x"})
    with (
        patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
        patch("app.engine.game_engine.record_match", new=AsyncMock()) as record,
    ):
        await engine.report_game()
    assert record.await_args.args[1].model_id == (None if byom else engine.model_id)


async def test_a_daily_match_gives_each_player_the_model_they_picked():
    players = (uuid4(), uuid4())
    picked = {players[0]: uuid4(), players[1]: uuid4()}
    with patch("app.engine.game_engine.OpenAIModelClient"):
        engine = GameEngine(uuid4(), players, picked[players[0]], player_models=picked)
    models = {picked[players[0]]: SimpleNamespace(api_model_id="model-a", display_name="Model A"),
              picked[players[1]]: SimpleNamespace(api_model_id="model-b", display_name="Model B")}
    with (
        patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()),
        patch("app.engine.game_engine.ArenaService") as arenas,
        patch("app.engine.game_engine.TopicRepository") as topics,
        patch.object(engine, "play", new=AsyncMock()),
    ):
        arenas.return_value.get_active = AsyncMock(side_effect=lambda model_id: models[model_id])
        topics.return_value.get_random_active = AsyncMock(return_value=SimpleNamespace(topic="T"))
        engine.judge_clients = SimpleNamespace(client=SimpleNamespace(close=AsyncMock()))
        await engine.run()
    assert [engine.display_name(player) for player in players] == ["Model A", "Model B"]
    assert engine.model_names == {players[0]: "Model A", players[1]: "Model B"}
