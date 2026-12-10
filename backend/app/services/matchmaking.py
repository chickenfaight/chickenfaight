import asyncio
import logging
import random
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from app.db.session import SessionFactory
from app.engine.async_engine import AsyncGuestEngine, AsyncHostEngine
from app.engine.game_engine import GameEngine
from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.repositories.arena import ArenaRepository
from app.schemas.schemas import QueueMode, QueueStatus
from app.services.arena import BYOM_ARENA, BYOM_ARENA_ID
from app.services.async_challenges import AsyncChallengeService
from app.services.bilc_connections import BilcConnections
from app.services.challenge import today
from app.services.exceptions import AlreadyMatchedError, AlreadyQueuedError, AsyncNotAvailableError

logger = logging.getLogger(__name__)

QueueKey = tuple[UUID, date | None] | tuple[UUID, date | None, str]
BYOM_KEY: QueueKey = (BYOM_ARENA_ID, None)
# Cloud players wait in one queue per game whatever model they picked, and each plays their own:
# CLOUD_KEY for regular Debate matches, (CLOUD_QUEUE_ID, None, game) for other games, and
# (DAILY_QUEUE_ID, day) for a day's challenge.
CLOUD_QUEUE_ID = UUID("00000000-0000-4000-8000-0000000c10d0")
CLOUD_KEY: QueueKey = (CLOUD_QUEUE_ID, None)
DAILY_QUEUE_ID = UUID("00000000-0000-4000-8000-00000000da11")

def cloud_queue_key(game: str = DEFAULT_GAME) -> QueueKey:
    return CLOUD_KEY if game == DEFAULT_GAME else (CLOUD_QUEUE_ID, None, game)


def queue_game(key: QueueKey) -> str:
    return key[2] if len(key) == 3 else DEFAULT_GAME


# Like the cloud queue: players within this much Elo pair at once, anyone once either has waited
# this long. Model size plays no part.
ELO_WINDOW = 50
WIDEN_AFTER = 15.0

# Asynchronous challenges (PROTOCOL.md): a Cloud or Quick Queue player may post one after waiting
# ASYNC_OFFER_AFTER seconds, and one left alone in those queues for ASYNC_GUEST_AFTER answers one.
ASYNC_MODES = ("quick", "model")
ASYNC_OFFER_AFTER = 120.0
ASYNC_GUEST_AFTER = 10.0
ASYNC_SWEEP_EVERY = 30.0


@dataclass(frozen=True)
class ByomEntry:
    user_id: UUID
    device_id: UUID | None  # a BILC device, or
    elo: int  # on the BYOM ladder
    joined_at: float  # time.monotonic()
    endpoint_id: UUID | None = None  # a saved endpoint (BYOK), which is always ready
    device_model: str | None = None  # which of the device's offered models plays (`HELLO.models`)
    game: str = DEFAULT_GAME


@dataclass
class QueueEntry:
    key: QueueKey | None  # current queue, None while still in Quick Queue
    mode: QueueMode       # the player's original choice, even after a quick transfer
    joined_at: float
    model_display_name: str | None = None
    model_id: UUID | None = None  # the model the player picked; None for Quick Queue
    game: str = DEFAULT_GAME


def async_eligible(entry: QueueEntry) -> bool:
    """Async challenges are Debates only: a stored challenge carries no game."""
    return entry.mode in ASYNC_MODES and entry.game == DEFAULT_GAME


def pair_byom(entries: list[ByomEntry], now: float) -> list[tuple[ByomEntry, ByomEntry]]:
    """Pair BYOM players by Elo, longest-waiting first: within `ELO_WINDOW` at once, or anyone once
    either of the two has waited `WIDEN_AFTER` seconds. `entries` is in join order."""
    waiting = list(entries)
    pairs = []
    while waiting:
        first = waiting.pop(0)
        partner = next((
            other for other in waiting
            if abs(first.elo - other.elo) < ELO_WINDOW or now - min(first.joined_at, other.joined_at) > WIDEN_AFTER
        ), None)
        if partner is not None:
            waiting.remove(partner)
            pairs.append((first, partner))
    return pairs


class Matchmaker:
    def __init__(self, bilc: BilcConnections | None = None):
        self.bilc = bilc if bilc is not None else BilcConnections()
        # BYOM players wait here instead of `queues`: they pair by game and BYOM-ladder Elo (`pair_byom`).
        self.byom_queue: list[ByomEntry] = []
        # Cloud players wait in one queue per game (CLOUD_KEY for Debate, (CLOUD_QUEUE_ID, None, game)
        # for other games) or (DAILY_QUEUE_ID, day) for today's challenge; each keeps their own model.
        self.queues: defaultdict[QueueKey, list[tuple[UUID, float, int]]] = defaultdict(list)
        self.queued_users: dict[UUID, QueueEntry] = {}
        self.assignments: dict[UUID, UUID] = {}  # dict[user_id, match_id]
        self.randomqueue: deque[tuple[UUID, float]] = deque()
        self.engines: dict[UUID, GameEngine] = {}       # dict[match_id, engine]
        self.tasks: dict[UUID, asyncio.Task[None]] = {} # dict[match_id, async task]
        self.last_sweep = 0.0
        # Told (lobby_id, match_id) when a custom lobby's match ends (`LobbyService.match_ended`).
        self.on_lobby_match_end: Callable[[UUID, UUID], None] | None = None

    async def run(self):
        while True:
            await self.match_available_players()
            await self.match_async_guests()
            if time.monotonic() - self.last_sweep >= ASYNC_SWEEP_EVERY:
                self.last_sweep = time.monotonic()
                await self.sweep_async()
            await asyncio.sleep(1)

    def _pop_quick_for_game(self, game: str) -> tuple[UUID, float] | None:
        for entry in self.randomqueue:
            queued = self.queued_users.get(entry[0])
            if queued is not None and queued.game == game:
                self.randomqueue.remove(entry)
                return entry
        return None

    def async_model(self, user_id: UUID) -> UUID | None:
        """The model a queued player would post a challenge with (None from Quick Queue: the caller picks
        one), or AsyncNotAvailableError if they can't post yet."""
        if (match_id := self.active_match(user_id)) is not None:
            raise AlreadyMatchedError(user_id, match_id)
        entry = self.queued_users.get(user_id)
        if entry is None or not async_eligible(entry) or time.time() < entry.joined_at + ASYNC_OFFER_AFTER:
            raise AsyncNotAvailableError()
        return entry.model_id

    def start_async_host(self, user_id: UUID, model_id: UUID) -> UUID:
        """Leave the queue and open a one-player match to post a challenge; returns its ID."""
        self.async_model(user_id)  # checked again: the caller awaited the database since
        self.cancel(user_id)
        match_id = uuid4()
        self.assignments[user_id] = match_id
        self.start(AsyncHostEngine(match_id, user_id, model_id))
        return match_id

    def lone_async_guest(self) -> UUID | None:
        """The one player waiting for a Debate in the Cloud and Quick Queues, if they're alone and have
        waited ASYNC_GUEST_AFTER: nobody live could pair with them, so they may answer a challenge."""
        waiting = [(user_id, joined_at) for user_id, joined_at, _ in self.queues.get(CLOUD_KEY, [])]
        # Only Quick Queue players known to want another game are left out: anyone else could pair live.
        waiting += [item for item in self.randomqueue
                    if (queued := self.queued_users.get(item[0])) is None or queued.game == DEFAULT_GAME]
        if len(waiting) != 1 or time.time() - waiting[0][1] < ASYNC_GUEST_AFTER:
            return None
        return waiting[0][0]

    async def match_async_guests(self) -> None:
        user_id = self.lone_async_guest()
        if user_id is None:
            return
        try:
            async with SessionFactory() as session:
                claim = await AsyncChallengeService(session).claim_for(user_id)
        except SQLAlchemyError:
            logger.exception("Could not look for an async challenge; the player stays queued")
            return
        if claim is None:
            return
        # Claiming yielded control: the player may have left, or been paired live, in the meantime.
        if self.lone_async_guest() != user_id:
            try:
                async with SessionFactory() as session:
                    await AsyncChallengeService(session).release(claim.id)
            except SQLAlchemyError:
                logger.exception("Async challenge %s: couldn't release it; the sweep will", claim.id)
            return
        entry = self.queued_users[user_id]
        # A Quick Queue player plays the challenge's model.
        model_id = entry.model_id or claim.model_id
        self.cancel(user_id)
        self.assignments[user_id] = claim.id
        self.start(AsyncGuestEngine(claim, user_id, model_id))

    async def sweep_async(self) -> None:
        try:
            async with SessionFactory() as session:
                await AsyncChallengeService(session).sweep(running=set(self.engines))
        except SQLAlchemyError:
            logger.exception("Could not expire async challenges; retrying later")

    async def match_available_players(self):
        day = today()
        for key in list(self.queues):
            if key[1] is not None and key[1] < day:
                for user_id, _, _ in self.queues.pop(key):
                    del self.queued_users[user_id]

        for key, queue in self.queues.items():
            challenge_day = key[1]
            game = queue_game(key)
            # A Quick Queue player for the same game can fill an odd regular queue, playing their opponent's model.
            if challenge_day is None and self.randomqueue and len(queue) % 2 == 1:
                quick_entry = self._pop_quick_for_game(game)
                if quick_entry is not None:
                    user_id, joined_at = quick_entry
                    queue.append((user_id, joined_at, 1000))
                    self.queued_users[user_id].key = key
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

                chosen = {user_id: self.queued_users.pop(user_id).model_id for user_id, _, _ in players}
                picked = {user_id: model_id for user_id, model_id in chosen.items() if model_id is not None}
                self.assignments[players[0][0]] = match_id
                self.assignments[players[1][0]] = match_id
                # At least one of the two picked a model (a Quick Queue player only fills in).
                model_id = picked.get(players[0][0]) or picked[players[1][0]]
                kwargs: dict = {"player_models": picked}
                if game != DEFAULT_GAME:
                    kwargs["game_type"] = get_game_type(game)
                self.start(GameEngine(match_id, (players[0][0], players[1][0]), model_id,
                                      challenge_day, **kwargs))
        self.match_byom_players()
        await self.match_quick_players()

    async def match_quick_players(self) -> None:
        """Pair remaining Quick Queue players of the same game after all arena queues have had their turn."""
        counts: defaultdict[str, int] = defaultdict(int)
        for user_id, _ in self.randomqueue:
            entry = self.queued_users.get(user_id)
            if entry is not None:
                counts[entry.game] += 1
        if not any(count >= 2 for count in counts.values()):
            return
        try:
            async with SessionFactory() as session:
                model_ids = await ArenaRepository(session).get_queueable_model_ids()
        except SQLAlchemyError:
            logger.exception("Could not load models for Quick Queue; players remain queued")
            return
        if not model_ids:
            return
        # Loading the catalogue yields control: players may have cancelled in the meantime.
        by_game: defaultdict[str, list[tuple[UUID, float]]] = defaultdict(list)
        for item in self.randomqueue:
            entry = self.queued_users.get(item[0])
            if entry is not None:
                by_game[entry.game].append(item)
        for game, items in by_game.items():
            while len(items) >= 2:
                first_item, second_item = items.pop(0), items.pop(0)
                self.randomqueue.remove(first_item)
                self.randomqueue.remove(second_item)
                model_id = random.choice(model_ids)
                players = (first_item[0], second_item[0])
                match_id = uuid4()
                for user_id in players:
                    del self.queued_users[user_id]
                    self.assignments[user_id] = match_id
                kwargs = {"game_type": get_game_type(game)} if game != DEFAULT_GAME else {}
                self.start(GameEngine(match_id, players, model_id, **kwargs))

    def match_byom_players(self) -> None:
        # Devices that went offline (or got busy) since queueing wait without being paired.
        ready = [entry for entry in self.byom_queue
                 if entry.device_id is None or self.bilc.status(entry.device_id) == "idle"]
        by_game: defaultdict[str, list[ByomEntry]] = defaultdict(list)
        for entry in ready:
            by_game[entry.game].append(entry)
        now = time.monotonic()
        for game, entries in by_game.items():
            for first, second in pair_byom(entries, now):
                match_id = uuid4()
                reserved = []
                for entry in (first, second):
                    if entry.device_id is not None:
                        if not self.bilc.reserve(entry.device_id, match_id, entry.device_model):
                            break
                        reserved.append(entry.device_id)
                else:
                    reserved = None
                if reserved is not None:  # a device was taken: undo, and try again next pass
                    for device_id in reserved:
                        self.bilc.release(device_id, match_id)
                    continue
                for entry in (first, second):
                    self.byom_queue.remove(entry)
                    del self.queued_users[entry.user_id]
                    self.assignments[entry.user_id] = match_id
                devices = {entry.user_id: entry.device_id for entry in (first, second) if entry.device_id is not None}
                endpoints = {entry.user_id: entry.endpoint_id for entry in (first, second) if entry.endpoint_id is not None}
                device_models = {entry.user_id: entry.device_model for entry in (first, second) if entry.device_model is not None}
                kwargs: dict = {"devices": devices, "bilc": self.bilc, "endpoints": endpoints, "device_models": device_models}
                if game != DEFAULT_GAME:
                    kwargs["game_type"] = get_game_type(game)
                self.start(GameEngine(match_id, (first.user_id, second.user_id), BYOM_ARENA_ID, **kwargs))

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
            # A challenge whose match crashed before any result can wait for someone else.
            if isinstance(game, AsyncGuestEngine) and game.result is None:
                try:
                    async with SessionFactory() as session:
                        await AsyncChallengeService(session).release(game.match_id)
                except SQLAlchemyError:
                    logger.exception("Async challenge %s: couldn't release it; the sweep will", game.match_id)

            self.engines.pop(game.match_id, None)
            self.tasks.pop(game.match_id, None)
            if getattr(game, "lobby_id", None) is not None and self.on_lobby_match_end is not None:
                try:
                    self.on_lobby_match_end(game.lobby_id, game.match_id)
                except Exception:
                    logger.exception("Match %s: couldn't return its lobby to waiting", game.match_id)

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
        model_display_name: str | None = None,
        game: str = DEFAULT_GAME,
    ) -> None:
        game = get_game_type(game).name
        self.check_free(user_id)
        joined_at = time.time()
        if model_id is None:
            self.randomqueue.append((user_id, joined_at))
            self.queued_users[user_id] = QueueEntry(None, "quick", joined_at, game=game)
        else:
            key = (DAILY_QUEUE_ID, challenge_day) if challenge_day else cloud_queue_key(game)
            self.queues[key].append((user_id, joined_at, elo))
            self.queued_users[user_id] = QueueEntry(
                key, "daily" if challenge_day else "model", joined_at,
                model_display_name, model_id, game=game,
            )

    def register_byom(
        self,
        user_id: UUID,
        device_id: UUID | None,
        elo: int,
        endpoint_id: UUID | None = None,
        device_model: str | None = None,
        *,
        game: str = DEFAULT_GAME,
    ) -> None:
        """Queue for the BYOM arena with one of the user's devices (the route checked it's idle) or
        saved endpoints."""
        game = get_game_type(game).name
        self.check_free(user_id)
        self.byom_queue.append(ByomEntry(user_id, device_id, elo, time.monotonic(), endpoint_id, device_model, game=game))
        self.queued_users[user_id] = QueueEntry(BYOM_KEY, "byom", time.time(), BYOM_ARENA.display_name, game=game)

    def check_free(self, user_id: UUID) -> None:
        if user_id in self.queued_users:
            raise AlreadyQueuedError(user_id)
        if (match_id := self.active_match(user_id)) is not None:
            raise AlreadyMatchedError(user_id, match_id)

    def get_status(self, user_id: UUID) -> QueueStatus:
        if (match_id := self.active_match(user_id)) is not None:
            return {
                "status": "matched",
                "match_id": str(match_id),
            }

        if (entry := self.queued_users.get(user_id)) is not None:
            return {
                "status": "queued",
                "queue": {
                    "mode": entry.mode,
                    "game": entry.game,
                    "model_id": (str(entry.model_id or entry.key[0])
                                 if entry.key is not None and entry.mode != "quick" else None),
                    "model_display_name": entry.model_display_name,
                    "joined_at": datetime.fromtimestamp(entry.joined_at, UTC),
                    "elapsed_seconds": max(0, int(time.time() - entry.joined_at)),
                    "async_available_at": (datetime.fromtimestamp(entry.joined_at + ASYNC_OFFER_AFTER, UTC)
                                           if async_eligible(entry) else None),
                },
            }

        return {"status": "none"}

    def remove_user(self, user_id: UUID) -> None:
        """Leave any queue, or forfeit an undecided match before both arguments finish."""
        if (match_id := self.active_match(user_id)) is not None:
            self.engines[match_id].resign(user_id)
        else:
            self.cancel(user_id)

    def cancel(self, user_id: UUID):
        if (match_id := self.active_match(user_id)) is not None:
            raise AlreadyMatchedError(user_id, match_id)

        entry = self.queued_users.get(user_id)
        if entry is None:
            return

        key = entry.key
        if key is None:
            self.randomqueue = deque(item for item in self.randomqueue if item[0] != user_id)
        elif key == BYOM_KEY:
            self.byom_queue = [item for item in self.byom_queue if item.user_id != user_id]
        else:
            self.queues[key] = [item for item in self.queues[key] if item[0] != user_id]
        del self.queued_users[user_id]
