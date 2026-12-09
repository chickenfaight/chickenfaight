"""The two engines of an asynchronous challenge (PROTOCOL.md, "Asynchronous challenges").

`AsyncHostEngine` is a one-player match: its player picks a side and writes a prompt, which is stored
for a later opponent; nothing is played or recorded. `AsyncGuestEngine` is an ordinary match against a
stored challenge: the author is "joined" without a socket, with their side and prompt already set, and
the result is recorded as usual (`record_match` then deletes the challenge and notifies its author)."""

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.db.session import SessionFactory
from app.engine.game_engine import GameEngine, Side
from app.models import Topic
from app.services.async_challenges import AsyncChallengeService, ClaimedChallenge

logger = logging.getLogger(__name__)


def other_side(side: str) -> Side:
    return "con" if side == "pro" else "pro"


class AsyncHostEngine(GameEngine):
    """Posting a challenge: JOIN, side selection, the prompt window, then `ASYNC_SUBMITTED`."""
    async_role = "host"

    def __init__(self, match_id: UUID, player: UUID, model_id: UUID):
        super().__init__(match_id, (player,), model_id, player_models={player: model_id})
        self.author = player
        self.posting = False  # once the prompt is being saved, leaving can't take it back
        self.expires_at: datetime | None = None

    def assign_sides(self, player: UUID | None = None, side: Side = "pro") -> None:
        if self.sides:
            return
        self.sides = {self.author: side if player is not None else random.choice(("pro", "con"))}
        self.sides_assigned.set()

    def resign(self, player: UUID, *, rated: bool = False) -> None:
        if self.posting or self.result is not None:
            return
        if self.decide({"winner": None, "status": "voided", "end_reason": "resigned",
                        "reason": "You left, so no challenge was posted."}):
            self.resigned.set()

    async def report_game(self) -> None:
        """Nothing is played, so there is nothing to record."""
        self.reported = True

    async def play(self) -> None:
        if not await self.wait_for_players():
            return
        await self.select_sides()
        async with self.setup_lock:
            if self.result is not None:
                return
            self.prompt_deadline = datetime.now(timezone.utc) + timedelta(seconds=self.PROMPT_WINDOW_SECONDS)
            await self.broadcast_initial_game_state()
        try:
            async with asyncio.timeout(self.PROMPT_WINDOW_SECONDS):
                await self.prompt_received[self.author].wait()
        except TimeoutError:
            await self.broadcast_result({"winner": None, "status": "voided", "end_reason": "no_prompt",
                                         "reason": "You didn't submit a prompt in time, so no challenge was posted."})
            return
        if self.result is not None:
            return
        self.posting = True
        try:
            async with SessionFactory() as session:
                self.expires_at = await AsyncChallengeService(session).post(
                    challenge_id=self.match_id, user_id=self.author, model_id=self.player_models[self.author],
                    topic_id=self.topic.id, side=self.sides[self.author], prompt=self.prompts[self.author],
                )
        except (IntegrityError, SQLAlchemyError) as exc:
            already = isinstance(exc, IntegrityError)
            if not already:
                logger.exception("Match %s: couldn't save the async challenge", self.match_id)
            await self.broadcast_result({
                "winner": None, "status": "voided", "end_reason": "model_failure",
                "reason": ("You already have a challenge waiting, so this one wasn't posted." if already
                           else "Your challenge couldn't be saved. Try again later."),
            })
            return
        async with self.setup_lock:
            await self.broadcast_notification({"type": "ASYNC_SUBMITTED", "payload": {
                "challenge_id": str(self.match_id), "expires_at": self.expires_at.isoformat()}})


class AsyncGuestEngine(GameEngine):
    """Answering a challenge: a normal match whose author plays from their stored side and prompt."""
    async_role = "guest"

    def __init__(self, challenge: ClaimedChallenge, guest: UUID, guest_model_id: UUID):
        host = challenge.host
        super().__init__(challenge.id, (host, guest), challenge.model_id,
                         player_models={host: challenge.model_id, guest: guest_model_id})
        self.host = host
        self.topic_id = challenge.topic_id
        # Sides were settled when the challenge was posted; the author is present only as their prompt.
        self.sides = {host: challenge.side, guest: other_side(challenge.side)}
        self.sides_assigned.set()
        self.joined.add(host)
        self.prompts[host] = challenge.prompt
        self.prompt_received[host].set()

    async def load_topic(self, session) -> Topic | None:
        return await session.get(Topic, self.topic_id)

    async def select_sides(self) -> None:
        """Already chosen by the challenge's author."""
