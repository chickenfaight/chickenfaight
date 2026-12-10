"""The engines of an asynchronous challenge: posting one (one player) and answering one (the author
plays from their stored side and prompt without a socket)."""
import asyncio
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from app.engine.async_engine import AsyncGuestEngine, AsyncHostEngine
from app.services.async_challenges import ClaimedChallenge
from test_engine_heartbeat import Socket
from test_engine_prompt import RecordingClient
from verdict_fixture import scored_verdict

HOST_PROMPT = "HOST SECRET STRATEGY: argue with farm statistics."


class Connection:
    """One browser on the match socket, keeping everything the engine sent it."""

    def __init__(self, engine, user_id):
        self.socket = Socket()
        self.received: list[dict] = []
        self.task = asyncio.create_task(engine.handle_connection(user_id, self.socket))

    async def send(self, kind, payload=None):
        await self.socket.messages.put({"type": kind, "payload": payload or {}})

    async def wait_for(self, kind, timeout=2.0) -> dict:
        while True:
            message = await asyncio.wait_for(self.socket.sent.get(), timeout)
            self.received.append(message)
            if message["type"] == kind:
                return message["payload"]

    def types(self) -> list[str]:
        return [message["type"] for message in self.received]


class AsyncEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.host, self.guest = uuid4(), uuid4()
        self.topic = SimpleNamespace(
            id=uuid4(), category="Food", topic="Should cities fund urban farms?",
            pro_position="Cities should fund urban farms.", con_position="Cities should not fund urban farms.",
        )
        self.clients: list[RecordingClient] = []
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        clients = self.clients

        class Client(RecordingClient):
            def __init__(inner, model=None):
                super().__init__(model)
                clients.append(inner)

        self.stack.enter_context(patch("app.engine.game_engine.SessionFactory", return_value=AsyncMock()))
        arenas = self.stack.enter_context(patch("app.engine.game_engine.ArenaService"))
        arenas.return_value.get_active = AsyncMock(return_value=SimpleNamespace(api_model_id="test-model", display_name="Test model"))
        self.stack.enter_context(patch("app.engine.game_engine.OpenAIModelClient", Client))

    def judged(self, engine):
        engine.judge_clients = SimpleNamespace(
            judge=AsyncMock(return_value=scored_verdict("pro", "Better supported.")),
            client=SimpleNamespace(close=AsyncMock()),
        )
        engine.load_topic = AsyncMock(return_value=self.topic)
        return engine

    def guest_engine(self) -> AsyncGuestEngine:
        claim = ClaimedChallenge(uuid4(), self.host, "pro", HOST_PROMPT, uuid4(), self.topic.id)
        return self.judged(AsyncGuestEngine(claim, self.guest, uuid4()))

    def host_engine(self) -> AsyncHostEngine:
        return self.judged(AsyncHostEngine(uuid4(), self.host, uuid4()))

    async def finish(self, run, *connections):
        await asyncio.wait_for(run, 2)
        for connection in connections:
            await asyncio.wait_for(connection.task, 2)

    # Answering a challenge.

    async def test_guest_plays_a_full_match_against_the_stored_prompt(self):
        engine = self.guest_engine()
        run = asyncio.create_task(engine.run())
        guest = Connection(engine, self.guest)
        await guest.send("JOIN", {"protocol_version": 1})
        intro = await guest.wait_for("MATCH_INTRO")
        self.assertEqual(intro["you"], "con")
        state = await guest.wait_for("MATCH_STATE")
        self.assertEqual(state["async"], "guest")
        self.assertEqual({(p["user_id"], p["side"]) for p in state["participants"]},
                         {(str(self.host), "pro"), (str(self.guest), "con")})
        await guest.send("SUBMIT_PROMPT", {"prompt": "Guest strategy."})
        result = await guest.wait_for("MATCH_RESULT")
        await self.finish(run, guest)

        self.assertNotIn("SIDE_SELECTION_OPEN", guest.types())
        self.assertEqual((result["status"], result["winner"], result["end_reason"]), ("completed", "pro", "judged"))
        self.assertEqual(len(result["turns"]), 4)
        # The author's prompt steered their side's turns and never reached the other player.
        calls = [call for client in self.clients for call in client.calls]
        self.assertEqual(len(calls), 4)
        self.assertEqual(sum(HOST_PROMPT in messages[1]["content"] for messages, _ in calls), 2)
        self.assertNotIn("HOST SECRET", str(guest.received))
        self.assertNotIn("HOST SECRET", str(engine.judge_clients.judge.await_args))
        engine.report_game.assert_awaited()

    async def test_guest_who_never_joins_forfeits_to_the_author(self):
        engine = self.guest_engine()
        engine.JOIN_WINDOW_SECONDS = 0.05
        await asyncio.wait_for(engine.run(), 2)
        self.assertEqual((engine.result["status"], engine.result["winner"], engine.result["end_reason"]),
                         ("forfeited", "pro", "no_show"))
        self.assertFalse(self.clients[0].calls if self.clients else [])

    async def test_guest_who_misses_the_prompt_deadline_forfeits_to_the_author(self):
        engine = self.guest_engine()
        engine.PROMPT_WINDOW_SECONDS = 0.1
        run = asyncio.create_task(engine.run())
        guest = Connection(engine, self.guest)
        await guest.send("JOIN", {"protocol_version": 1})
        result = await guest.wait_for("MATCH_RESULT")
        await self.finish(run, guest)
        self.assertEqual((result["status"], result["winner"], result["end_reason"]), ("forfeited", "pro", "no_prompt"))
        engine.judge_clients.judge.assert_not_awaited()

    async def test_the_author_cannot_connect_or_choose_a_side(self):
        engine = self.guest_engine()
        self.assertEqual(engine.sides, {self.host: "pro", self.guest: "con"})
        await engine.receive_side_choice(self.guest, Socket(), {"side": "pro"})
        self.assertEqual(engine.sides[self.guest], "con")

    # Posting a challenge.

    async def test_host_picks_a_side_writes_a_prompt_and_posts_it(self):
        expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
        engine = self.host_engine()
        with (patch("app.engine.async_engine.SessionFactory", return_value=AsyncMock()),
              patch("app.engine.async_engine.AsyncChallengeService") as service):
            service.return_value.post = AsyncMock(return_value=expires_at)
            run = asyncio.create_task(engine.run())
            host = Connection(engine, self.host)
            await host.send("JOIN", {"protocol_version": 1})
            await host.wait_for("SIDE_SELECTION_OPEN")
            await host.send("CHOOSE_SIDE", {"side": "con"})
            state = await host.wait_for("MATCH_STATE")
            self.assertEqual((state["async"], state["you"], len(state["participants"])), ("host", "con", 1))
            await host.send("SUBMIT_PROMPT", {"prompt": "My plan."})
            submitted = await host.wait_for("ASYNC_SUBMITTED")
            await self.finish(run, host)

        self.assertEqual(submitted, {"challenge_id": str(engine.match_id), "expires_at": expires_at.isoformat()})
        service.return_value.post.assert_awaited_once_with(
            challenge_id=engine.match_id, user_id=self.host, model_id=engine.player_models[self.host],
            topic_id=self.topic.id, side="con", prompt="My plan.",
        )
        self.assertIsNone(engine.result)
        self.assertNotIn("MATCH_RESULT", host.types())
        self.assertFalse(any(client.calls for client in self.clients))  # nothing is generated yet
        engine.judge_clients.judge.assert_not_awaited()

    async def test_host_without_a_prompt_posts_nothing(self):
        engine = self.host_engine()
        engine.PROMPT_WINDOW_SECONDS = 0.1
        engine.SIDE_SELECTION_SECONDS = 0.05
        with patch("app.engine.async_engine.AsyncChallengeService") as service:
            run = asyncio.create_task(engine.run())
            host = Connection(engine, self.host)
            await host.send("JOIN", {"protocol_version": 1})
            result = await host.wait_for("MATCH_RESULT")
            await self.finish(run, host)
        self.assertEqual((result["status"], result["end_reason"]), ("voided", "no_prompt"))
        service.assert_not_called()

    async def test_host_who_leaves_posts_nothing(self):
        engine = self.host_engine()
        with patch("app.engine.async_engine.AsyncChallengeService") as service:
            run = asyncio.create_task(engine.run())
            host = Connection(engine, self.host)
            await host.send("JOIN", {"protocol_version": 1})
            await host.wait_for("SIDE_SELECTION_OPEN")
            await host.send("CHOOSE_SIDE", {"side": "pro"})
            await host.wait_for("MATCH_STATE")
            await host.send("RESIGN")
            result = await host.wait_for("MATCH_RESULT")
            await self.finish(run, host)
        self.assertEqual((result["status"], result["end_reason"], result["winner"]), ("voided", "resigned", None))
        service.assert_not_called()

    async def test_host_with_a_challenge_already_waiting_is_told(self):
        engine = self.host_engine()
        with (patch("app.engine.async_engine.SessionFactory", return_value=AsyncMock()),
              patch("app.engine.async_engine.AsyncChallengeService") as service):
            service.return_value.post = AsyncMock(side_effect=IntegrityError("insert", {}, Exception("unique")))
            run = asyncio.create_task(engine.run())
            host = Connection(engine, self.host)
            await host.send("JOIN", {"protocol_version": 1})
            await host.wait_for("SIDE_SELECTION_OPEN")
            await host.send("CHOOSE_SIDE", {"side": "pro"})
            await host.wait_for("MATCH_STATE")
            await host.send("SUBMIT_PROMPT", {"prompt": "My plan."})
            result = await host.wait_for("MATCH_RESULT")
            await self.finish(run, host)
        self.assertEqual(result["status"], "voided")
        self.assertIn("already have a challenge", result["reason"])
