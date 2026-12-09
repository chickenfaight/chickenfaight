import asyncio
import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from app.engine.game_engine import GameEngine
from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.services.arena import BYOM_ARENA_ID
from app.services.bilc_connections import BilcConnections
from app.services.bilc_rules import SizeClass, class_distance
from app.services.exceptions import AlreadyMatchedError, AlreadyQueuedError

logger = logging.getLogger(__name__)

QueueKey = tuple[UUID, date | None, str]
QuickQueueKey = tuple[Literal["quick"], str]
ByomQueueKey = tuple[Literal["byom"], str]
UserQueueKey = QueueKey | QuickQueueKey | ByomQueueKey

# How long a BYOM player waits for their own size class before neighboring classes are allowed.
BYOM_WIDEN_AFTER = 30.0


@dataclass(frozen=True)
class ByomEntry:
    user_id: UUID
    device_id: UUID
    size_class: SizeClass
    joined_at: float  # time.monotonic()
    game: str = DEFAULT_GAME


def pair_byom(entries: list[ByomEntry], now: float, widen_after: float = BYOM_WIDEN_AFTER) -> list[tuple[ByomEntry, ByomEntry]]:
    """Pair BYOM players, longest-waiting first: within a size class, or with a neighboring class
    once either of the two has waited `widen_after` seconds. `entries` is in join order."""
    waiting = list(entries)
    pairs = []
    while waiting:
        first = waiting.pop(0)
        partner = next((other for other in waiting if other.size_class == first.size_class), None)
        if partner is None:
            partner = next((
                other for other in waiting
                if class_distance(first.size_class, other.size_class) == 1
                and now - min(first.joined_at, other.joined_at) >= widen_after
            ), None)
        if partner is not None:
            waiting.remove(partner)
            pairs.append((first, partner))
    return pairs


class Matchmaker:
    def __init__(self, bilc: BilcConnections | None = None):
        self.bilc = bilc if bilc is not None else BilcConnections()
        # BYOM players wait here instead of `queues`: they pair by game and device size class (`pair_byom`).
        self.byom_queue: list[ByomEntry] = []
        # One queue per (model_id, challenge_day, game): regular matches use challenge_day None; daily-challenge
        # players wait in their own queue so they only meet others playing today's challenge.
        self.queues: defaultdict[QueueKey, list[tuple[UUID, float, int]]] = defaultdict(list)
        self.queued_users: dict[UUID, UserQueueKey] = {}
        self.assignments: dict[UUID, UUID] = {}  # dict[user_id, match_id]
        # Quick Queue per game; emptied keys are removed so bool(self.randomqueue) is False when idle.
        self.randomqueue: defaultdict[str, deque[tuple[UUID, float]]] = defaultdict(deque)
        self.engines: dict[UUID, GameEngine] = {}       # dict[match_id, engine]
        self.tasks: dict[UUID, asyncio.Task[None]] = {} # dict[match_id, async task]

    async def run(self):
        while True:
            await self.match_available_players()
            await asyncio.sleep(1)

    async def match_available_players(self):
        for (model_id, challenge_day, game), queue in self.queues.items():
            quick = self.randomqueue.get(game)
            if challenge_day is None and quick and len(queue) % 2 == 1:
                user_id, joined_at = quick.popleft()
                if not quick:
                    del self.randomqueue[game]
                queue.append((user_id, joined_at, 1000))
                self.queued_users[user_id] = (model_id, challenge_day, game)
            while len(queue) >= 2:
                player1pos = -1
                player2pos = -1
                for i in range(0, len(queue)):
                    player1 = queue[i]
                    for j in range(i + 1, len(queue)):
                        player2 = queue[j]
                        if abs(player1[2] - player2[2]) < 50 or (time.time() - player1[1]) > 15:
                            player1pos = i
                            player2pos = j
                            break
                    if player1pos > -1:
                        break

                if player1pos == -1:
                    break

                match_id = uuid4()
                player1 = queue[player1pos]
                player2 = queue[player2pos]
                players = (player1, player2)
                queue.remove(player1)
                queue.remove(player2)

                del self.queued_users[players[0][0]]
                del self.queued_users[players[1][0]]
                self.assignments[players[0][0]] = match_id
                self.assignments[players[1][0]] = match_id

                self.start(GameEngine(
                    match_id,
                    (players[0][0], players[1][0]),
                    model_id,
                    challenge_day,
                    game_type=get_game_type(game),
                ))
        self.match_byom_players()

    def match_byom_players(self) -> None:
        # Devices that went offline (or got busy) since queueing wait without being paired.
        ready = [entry for entry in self.byom_queue if self.bilc.status(entry.device_id) == "idle"]
        by_game: defaultdict[str, list[ByomEntry]] = defaultdict(list)
        for entry in ready:
            by_game[entry.game].append(entry)
        now = time.monotonic()
        for game, entries in by_game.items():
            for first, second in pair_byom(entries, now):
                match_id = uuid4()
                if not self.bilc.reserve(first.device_id, match_id):
                    continue
                if not self.bilc.reserve(second.device_id, match_id):
                    self.bilc.release(first.device_id, match_id)
                    continue
                for entry in (first, second):
                    self.byom_queue.remove(entry)
                    del self.queued_users[entry.user_id]
                    self.assignments[entry.user_id] = match_id
                devices = {first.user_id: first.device_id, second.user_id: second.device_id}
                self.start(GameEngine(
                    match_id,
                    (first.user_id, second.user_id),
                    BYOM_ARENA_ID,
                    devices=devices,
                    bilc=self.bilc,
                    game_type=get_game_type(game),
                ))

    def start(self, game: GameEngine) -> None:
        self.engines[game.match_id] = game
        self.tasks[game.match_id] = asyncio.create_task(
            self.run_match(game),
            name=f"match-{game.match_id}",
        )

    async def run_match(self, game: GameEngine):
        try:
            await game.run()
        except Exception:
            # Nothing awaits this task, so log here or the error is lost.
            logger.exception("Match %s crashed", game.match_id)
        finally:
            for user_id in game.players:
                if self.assignments.get(user_id) == game.match_id:
                    self.assignments.pop(user_id, None)
            # The engine frees its devices when it ends; this covers a crash before that.
            for device_id in game.devices.values():
                self.bilc.release(device_id, game.match_id)

            self.engines.pop(game.match_id, None)
            self.tasks.pop(game.match_id, None)

    async def close(self) -> None:
        """Await match cancellation before disposing the database."""
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.queues.clear()
        self.randomqueue.clear()
        self.byom_queue.clear()
        self.queued_users.clear()

    def active_match(self, user_id: UUID) -> UUID | None:
        """The user's match, unless its result is decided (it's only cleaning up)."""
        match_id = self.assignments.get(user_id)
        engine = self.engines.get(match_id) if match_id else None
        if match_id is None or (engine is not None and engine.result is not None):
            return None
        return match_id

    def register(
        self,
        user_id: UUID,
        model_id: UUID | None,
        elo: int,
        challenge_day: date | None = None,
        *,
        game: str = DEFAULT_GAME,
    ):
        game = get_game_type(game).name
        self.check_free(user_id)
        if model_id is None:
            self.randomqueue[game].append((user_id, time.time()))
            self.queued_users[user_id] = ("quick", game)
        else:
            key: QueueKey = (model_id, challenge_day, game)
            self.queues[key].append((user_id, time.time(), elo))
            self.queued_users[user_id] = key

    def register_byom(
        self,
        user_id: UUID,
        device_id: UUID,
        size_class: SizeClass,
        *,
        game: str = DEFAULT_GAME,
    ) -> None:
        """Queue for the BYOM arena with one of the user's devices (the route checked it's idle)."""
        game = get_game_type(game).name
        self.check_free(user_id)
        self.byom_queue.append(ByomEntry(user_id, device_id, size_class, time.monotonic(), game=game))
        self.queued_users[user_id] = ("byom", game)

    def check_free(self, user_id: UUID) -> None:
        if user_id in self.queued_users:
            raise AlreadyQueuedError(user_id)
        if (match_id := self.active_match(user_id)) is not None:
            raise AlreadyMatchedError(user_id, match_id)

    def get_status(self, user_id: UUID) -> dict[str, str]:
        if (match_id := self.active_match(user_id)) is not None:
            return {
                "status": "matched",
                "match_id": str(match_id),
            }

        if user_id in self.queued_users:
            return {"status": "queued"}

        return {"status": "none"}

    def remove_user(self, user_id: UUID) -> None:
        """Take a user out of matchmaking entirely (account deletion): leave any queue, and
        forfeit a live match so the opponent gets the win."""
        if (match_id := self.active_match(user_id)) is not None:
            self.engines[match_id].resign(user_id)
        else:
            self.cancel(user_id)

    def cancel(self, user_id: UUID):
        if (match_id := self.active_match(user_id)) is not None:
            raise AlreadyMatchedError(user_id, match_id)

        if user_id not in self.queued_users:
            return

        key = self.queued_users[user_id]
        if len(key) == 2 and key[0] == "quick":
            game = key[1]
            remaining = deque(entry for entry in self.randomqueue[game] if entry[0] != user_id)
            if remaining:
                self.randomqueue[game] = remaining
            else:
                self.randomqueue.pop(game, None)
        elif len(key) == 2 and key[0] == "byom":
            self.byom_queue = [entry for entry in self.byom_queue if entry.user_id != user_id]
        else:
            self.queues[key] = [entry for entry in self.queues[key] if entry[0] != user_id]
        del self.queued_users[user_id]
