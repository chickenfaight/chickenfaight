"""Custom lobbies (PROTOCOL.md, "Custom lobbies"): a host, up to eight friends, two seats, and chat.

Held in this process's memory, like matchmaking, and gone on restart. The rules live here; the
routes (`app/api/lobbies.py`) do the database checks (friendship, model ownership, topics) before
calling in, and every change reaches members as `LOBBY_UPDATE` through the `SocialHub`.
"""

import asyncio
import logging
import unicodedata
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.services.exceptions import (
    FriendOfflineError,
    InLobbyError,
    LobbyForbiddenError,
    LobbyFullError,
    LobbyNotFoundError,
    LobbyNotReadyError,
    MessageInvalidError,
    TopicInvalidError,
)
from app.services.social import SocialHub
from app.services.tags import is_profane

logger = logging.getLogger(__name__)

MAX_MEMBERS = 8
INVITE_SECONDS = 120
MAX_MESSAGES = 100
MAX_MESSAGE_CHARS = 300
MAX_TOPIC_CHARS = 200
MAX_POSITION_CHARS = 255
CUSTOM_CATEGORY = "Custom"
DEFAULT_POSITIONS = ("For", "Against")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _plain(text: str) -> bool:
    """No control or invisible formatting characters, which could hide text or spoof others."""
    return not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in text)


def validate_message(text: str) -> str:
    text = text.strip()
    if not 1 <= len(text) <= MAX_MESSAGE_CHARS or not _plain(text):
        raise MessageInvalidError()
    return text


def validate_custom_topic(topic: str, pro: str | None, con: str | None, game: str = DEFAULT_GAME) -> dict:
    """The host's typed topic, trimmed and checked; Debate positions default to For and Against."""
    game_type = get_game_type(game)
    topic_text = topic.strip()
    fields: dict[str, tuple[str, int, str]] = {
        "topic": (topic_text, MAX_TOPIC_CHARS, "The topic"),
    }
    if game_type.has_positions:
        fields["pro_position"] = ((pro or "").strip() or DEFAULT_POSITIONS[0], MAX_POSITION_CHARS, "The pro position")
        fields["con_position"] = ((con or "").strip() or DEFAULT_POSITIONS[1], MAX_POSITION_CHARS, "The con position")
    for value, limit, name in fields.values():
        if not 1 <= len(value) <= limit or not _plain(value):
            raise TopicInvalidError(f"{name} must be 1–{limit} characters of plain text.")
        if is_profane(value):
            raise TopicInvalidError(f"{name} isn't allowed. Try different wording.")
    result = {"category": CUSTOM_CATEGORY, "topic": topic_text}
    if game_type.has_positions:
        result["pro_position"] = fields["pro_position"][0]
        result["con_position"] = fields["con_position"][0]
    else:
        result["pro_position"] = ""
        result["con_position"] = ""
    return result


@dataclass(frozen=True)
class ModelPick:
    """A seated player's own model. `device_id` and `local_name` are internal, never sent."""
    kind: Literal["cloud", "device", "endpoint"]
    id: UUID
    name: str
    chicken: dict | None = None
    device_id: UUID | None = None
    local_name: str | None = None

    def public(self) -> dict:
        return {"kind": self.kind, "id": str(self.id), "name": self.name, "chicken": self.chicken}


@dataclass(frozen=True)
class TopicPick:
    kind: Literal["random", "listed", "custom"] = "random"
    topic_id: UUID | None = None
    topic: dict | None = None  # { category, topic, pro_position, con_position }

    def public(self) -> dict:
        return {"kind": self.kind, "topic_id": str(self.topic_id) if self.topic_id else None, "topic": self.topic}


@dataclass
class Member:
    user: dict  # UserPublic, as JSON
    joined_at: datetime


@dataclass
class Invite:
    user: dict
    expires_at: datetime
    timer: asyncio.TimerHandle | None = None


@dataclass
class Lobby:
    id: UUID
    host_id: UUID
    members: dict[UUID, Member]  # join order, which is also the order host passes in
    created_at: datetime
    seats: list[UUID | None] = field(default_factory=lambda: [None, None])
    models: dict[UUID, ModelPick] = field(default_factory=dict)  # by seated player
    game: str = DEFAULT_GAME
    topic: TopicPick = field(default_factory=TopicPick)
    invites: dict[UUID, Invite] = field(default_factory=dict)
    messages: deque = field(default_factory=lambda: deque(maxlen=MAX_MESSAGES))
    match_id: UUID | None = None
    match_players: tuple[UUID, UUID] | None = None
    judge: ModelPick | None = None  # the host's saved endpoint judging, or None for the site's judge

    def public(self) -> dict:
        return {
            "id": str(self.id),
            "host_id": str(self.host_id),
            "game": self.game,
            "members": [{"user": member.user, "joined_at": member.joined_at.isoformat()}
                        for member in self.members.values()],
            "seats": [{"user_id": str(user_id) if user_id else None,
                       "model": self.models[user_id].public() if user_id in self.models else None}
                      for user_id in self.seats],
            "topic": self.topic.public(),
            "invited": [invite.user for invite in self.invites.values()],
            "messages": list(self.messages),
            "match_id": str(self.match_id) if self.match_id else None,
            "judge": self.judge.public() if self.judge else None,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class StartPlan:
    """What the host's start asked for, checked again just before the match is created."""
    lobby_id: UUID
    players: tuple[UUID, UUID]
    picks: tuple[ModelPick, ModelPick]
    topic: TopicPick
    game: str = DEFAULT_GAME
    host_id: UUID | None = None
    judge: ModelPick | None = None


class LobbyService:
    def __init__(self, hub: SocialHub):
        self.hub = hub
        self.lobbies: dict[UUID, Lobby] = {}
        self.member_of: dict[UUID, UUID] = {}
        self.invited_to: dict[UUID, set[UUID]] = {}  # user -> lobby IDs with a pending invite
        # Called with (match_id, user_id) when a member leaves while their lobby's match runs, so
        # the engine can close their spectator socket.
        self.left_during_match: Callable[[UUID, UUID], None] | None = None
        hub.offline_listeners.append(self.on_offline)

    # Lookups

    def lobby_of(self, user_id: UUID) -> Lobby | None:
        lobby_id = self.member_of.get(user_id)
        return self.lobbies.get(lobby_id) if lobby_id else None

    def member_lobby(self, lobby_id: UUID, user_id: UUID) -> Lobby:
        lobby = self.lobbies.get(lobby_id)
        if lobby is None or user_id not in lobby.members:
            raise LobbyNotFoundError()
        return lobby

    def hosted_lobby(self, lobby_id: UUID, user_id: UUID) -> Lobby:
        lobby = self.member_lobby(lobby_id, user_id)
        if lobby.host_id != user_id:
            raise LobbyForbiddenError()
        return lobby

    def may_watch(self, lobby_id: UUID) -> Callable[[UUID], bool]:
        """For the engine: whether a user may watch this lobby's match right now."""
        def check(user_id: UUID) -> bool:
            lobby = self.lobbies.get(lobby_id)
            return (lobby is not None and user_id in lobby.members
                    and lobby.match_players is not None and user_id not in lobby.match_players)
        return check

    def pending_invites(self, user_id: UUID) -> list[dict]:
        invites = []
        for lobby_id in self.invited_to.get(user_id, ()):
            lobby = self.lobbies.get(lobby_id)
            if lobby is not None and user_id in lobby.invites:
                invites.append(self._invite_payload(lobby, lobby.invites[user_id]))
        return sorted(invites, key=lambda invite: invite["expires_at"], reverse=True)

    # Changes

    def create(self, user: dict) -> Lobby:
        user_id = UUID(user["id"])
        if user_id in self.member_of:
            raise InLobbyError("You're already in a lobby. Leave it first.")
        now = _now()
        lobby = Lobby(id=uuid4(), host_id=user_id, members={user_id: Member(user, now)}, created_at=now)
        self.lobbies[lobby.id] = lobby
        self.member_of[user_id] = lobby.id
        self._update(lobby)
        return lobby

    def set_settings(self, lobby_id: UUID, user_id: UUID, *, game: str | None = None,
                     topic: TopicPick | None = None) -> Lobby:
        lobby = self.hosted_lobby(lobby_id, user_id)
        if lobby.match_id is not None:
            raise LobbyNotReadyError("Wait for the current match to end.")
        if game is not None and game != lobby.game:
            lobby.game = game
            if topic is None:
                lobby.topic = TopicPick()
        if topic is not None:
            lobby.topic = topic
        self._update(lobby)
        return lobby

    def set_topic(self, lobby_id: UUID, user_id: UUID, topic: TopicPick) -> Lobby:
        return self.set_settings(lobby_id, user_id, topic=topic)

    def set_seat(self, lobby_id: UUID, user_id: UUID, seat: int, target: UUID | None) -> Lobby:
        lobby = self.hosted_lobby(lobby_id, user_id)
        if target is not None and target not in lobby.members:
            raise LobbyNotFoundError("That player isn't in the lobby.")
        if lobby.match_id is not None:
            raise LobbyNotReadyError("Wait for the current match to end.")
        if lobby.seats[seat] == target:
            return lobby
        if lobby.seats[seat] is not None:
            lobby.models.pop(lobby.seats[seat], None)
        if target is not None and target in lobby.seats:
            lobby.seats[lobby.seats.index(target)] = None
            lobby.models.pop(target, None)
        lobby.seats[seat] = target
        self._update(lobby)
        return lobby

    def set_judge(self, lobby_id: UUID, user_id: UUID, pick: ModelPick | None) -> Lobby:
        """The route has checked that `pick` is one of the host's own saved endpoints."""
        lobby = self.hosted_lobby(lobby_id, user_id)
        if lobby.match_id is not None:
            raise LobbyNotReadyError("Wait for the current match to end.")
        lobby.judge = pick
        self._update(lobby)
        return lobby

    def set_model(self, lobby_id: UUID, user_id: UUID, pick: ModelPick) -> Lobby:
        lobby = self.member_lobby(lobby_id, user_id)
        if user_id not in lobby.seats:
            raise LobbyForbiddenError("Only seated players pick a model, each their own.")
        if lobby.match_id is not None:
            raise LobbyNotReadyError("Wait for the current match to end.")
        lobby.models[user_id] = pick
        self._update(lobby)
        return lobby

    def invite(self, lobby_id: UUID, user_id: UUID, invitee: dict) -> None:
        """The route has checked that `invitee` is the host's friend."""
        lobby = self.hosted_lobby(lobby_id, user_id)
        invitee_id = UUID(invitee["id"])
        if invitee_id in lobby.members:
            return
        if not self.hub.is_online(invitee_id):
            raise FriendOfflineError()
        if len(lobby.members) >= MAX_MEMBERS:
            raise LobbyFullError()
        if (old := lobby.invites.get(invitee_id)) is not None and old.timer is not None:
            old.timer.cancel()
        invite = Invite(invitee, _now() + timedelta(seconds=INVITE_SECONDS))
        invite.timer = asyncio.get_running_loop().call_later(
            INVITE_SECONDS, self._expire_invite, lobby.id, invitee_id, invite)
        lobby.invites[invitee_id] = invite
        self.invited_to.setdefault(invitee_id, set()).add(lobby.id)
        self.hub.send([invitee_id], "LOBBY_INVITE", self._invite_payload(lobby, invite))
        self._update(lobby)

    def cancel_invite(self, lobby_id: UUID, user_id: UUID, invitee_id: UUID) -> None:
        """The host withdraws an invite, or the invitee declines their own."""
        lobby = self.lobbies.get(lobby_id)
        if lobby is None:
            return
        if user_id != invitee_id:
            if user_id not in lobby.members:
                raise LobbyNotFoundError()
            if lobby.host_id != user_id:
                raise LobbyForbiddenError()
        if self._drop_invite(lobby, invitee_id):
            self._update(lobby)

    def invited_lobby(self, lobby_id: UUID, user_id: UUID) -> Lobby:
        """Require a current pending invite without exposing the lobby to anyone else."""
        lobby = self.lobbies.get(lobby_id)
        if lobby is None or user_id not in lobby.invites or lobby.invites[user_id].expires_at <= _now():
            raise LobbyNotFoundError("That invite has expired or was withdrawn.")
        return lobby

    def revoke_invites_between(self, first: UUID, second: UUID) -> None:
        """A friendship ended. Withdraw any pending invite from either player to the other."""
        for host_id, invitee_id in ((first, second), (second, first)):
            lobby = self.lobby_of(host_id)
            if lobby is not None and lobby.host_id == host_id and self._drop_invite(lobby, invitee_id):
                self._update(lobby)

    def join(self, lobby_id: UUID, user: dict, *, host_id: UUID) -> Lobby:
        """Accept a pending invite after the route verifies friendship and matchmaking state."""
        user_id = UUID(user["id"])
        lobby = self.invited_lobby(lobby_id, user_id)
        if lobby.host_id != host_id:  # The host could change during the route's friendship check.
            raise LobbyNotFoundError("That invite has expired or was withdrawn.")
        if user_id in lobby.members:
            return lobby
        if len(lobby.members) >= MAX_MEMBERS:
            raise LobbyFullError()
        if (current := self.lobby_of(user_id)) is not None:
            self.remove(current.id, user_id, user_id)
        self._drop_invite(lobby, user_id, tell=False)
        lobby.members[user_id] = Member(user, _now())
        self.member_of[user_id] = lobby.id
        self._update(lobby)
        return lobby

    def remove(self, lobby_id: UUID, actor_id: UUID, target_id: UUID,
               reason: Literal["kicked", "left", "offline"] | None = None) -> None:
        """Leave (actor is target) or kick (host only, never a player in the running match)."""
        lobby = self.member_lobby(lobby_id, actor_id)
        if target_id not in lobby.members:
            raise LobbyNotFoundError("That player isn't in the lobby.")
        if actor_id != target_id:
            if lobby.host_id != actor_id:
                raise LobbyForbiddenError("Only the lobby's host can remove players.")
            if lobby.match_players is not None and target_id in lobby.match_players:
                raise LobbyNotReadyError("You can't remove a player during their match.")
            reason = "kicked"
        self._remove_member(lobby, target_id, reason or "left")

    def chat(self, lobby_id: UUID, user_id: UUID, text: str) -> dict:
        lobby = self.member_lobby(lobby_id, user_id)
        message = {"id": str(uuid4()), "sender": lobby.members[user_id].user,
                   "text": validate_message(text), "sent_at": _now().isoformat()}
        lobby.messages.append(message)
        self.hub.send(lobby.members, "LOBBY_CHAT", {"lobby_id": str(lobby.id), "message": message})
        return message

    # Starting and ending matches

    def plan_start(self, lobby_id: UUID, user_id: UUID) -> StartPlan:
        lobby = self.hosted_lobby(lobby_id, user_id)
        if lobby.match_id is not None:
            raise LobbyNotReadyError("A match from this lobby is still running.")
        if None in lobby.seats:
            raise LobbyNotReadyError("Fill both seats first.")
        first, second = lobby.seats
        missing = [lobby.members[player].user for player in (first, second) if player not in lobby.models]
        if missing:
            name = missing[0].get("username") or missing[0].get("tag") or "A player"
            raise LobbyNotReadyError(f"{name} hasn't picked a model yet.")
        return StartPlan(lobby.id, (first, second), (lobby.models[first], lobby.models[second]), lobby.topic,
                         lobby.game, lobby.host_id, lobby.judge)

    def still_planned(self, plan: StartPlan) -> bool:
        """Nothing changed while the route checked models and saved the topic."""
        lobby = self.lobbies.get(plan.lobby_id)
        return (lobby is not None and lobby.match_id is None and tuple(lobby.seats) == plan.players
                and tuple(lobby.models.get(player) for player in plan.players) == plan.picks
                and lobby.topic == plan.topic and lobby.game == plan.game
                and lobby.host_id == plan.host_id and lobby.judge == plan.judge)

    def started(self, plan: StartPlan, match_id: UUID) -> None:
        lobby = self.lobbies[plan.lobby_id]
        lobby.match_id, lobby.match_players = match_id, plan.players
        self.hub.send(lobby.members, "LOBBY_MATCH", {
            "lobby_id": str(lobby.id), "match_id": str(match_id), "players": [str(player) for player in plan.players]})
        self._update(lobby)

    def match_ended(self, lobby_id: UUID, match_id: UUID) -> None:
        """Back to the lobby for a rematch; players who went offline during it leave now."""
        lobby = self.lobbies.get(lobby_id)
        if lobby is None or lobby.match_id != match_id:
            return
        players = lobby.match_players or ()
        lobby.match_id, lobby.match_players = None, None
        gone = [player for player in players if player in lobby.members and not self.hub.is_online(player)]
        for player in gone:
            self._remove_member(lobby, player, "offline", update=False)
        if lobby.id in self.lobbies:
            self._update(lobby)

    def on_offline(self, user_id: UUID) -> None:
        for lobby_id in list(self.invited_to.get(user_id, ())):
            if (lobby := self.lobbies.get(lobby_id)) is not None and self._drop_invite(lobby, user_id):
                self._update(lobby)
        lobby = self.lobby_of(user_id)
        if lobby is None:
            return
        if lobby.match_players is not None and user_id in lobby.match_players:
            return  # stays until the match ends (`match_ended`)
        self._remove_member(lobby, user_id, "offline")

    def forget(self, user_id: UUID) -> None:
        """The account was deleted."""
        for lobby_id in list(self.invited_to.get(user_id, ())):
            if (lobby := self.lobbies.get(lobby_id)) is not None and self._drop_invite(lobby, user_id):
                self._update(lobby)
        if (lobby := self.lobby_of(user_id)) is not None:
            self._remove_member(lobby, user_id, "left")

    # Internals

    def _remove_member(self, lobby: Lobby, user_id: UUID, reason: str, *, update: bool = True) -> None:
        del lobby.members[user_id]
        self.member_of.pop(user_id, None)
        if user_id in lobby.seats:
            lobby.seats[lobby.seats.index(user_id)] = None
        lobby.models.pop(user_id, None)
        self.hub.send([user_id], "LOBBY_REMOVED", {"lobby_id": str(lobby.id), "reason": reason})
        if lobby.match_id is not None and self.left_during_match is not None:
            self.left_during_match(lobby.match_id, user_id)
        if not lobby.members:
            self._close(lobby)
            return
        if lobby.host_id == user_id:
            self._close_invites(lobby)
            lobby.host_id = next(iter(lobby.members))  # earliest joined
            lobby.judge = None  # the old host's endpoint judged; the new host picks their own
        if update:
            self._update(lobby)

    def _close(self, lobby: Lobby) -> None:
        self._close_invites(lobby)
        self.lobbies.pop(lobby.id, None)

    def _close_invites(self, lobby: Lobby) -> None:
        for invitee_id in list(lobby.invites):
            self._drop_invite(lobby, invitee_id)

    def _drop_invite(self, lobby: Lobby, invitee_id: UUID, *, tell: bool = True) -> bool:
        invite = lobby.invites.pop(invitee_id, None)
        if invite is None:
            return False
        if invite.timer is not None:
            invite.timer.cancel()
        if (pending := self.invited_to.get(invitee_id)) is not None:
            pending.discard(lobby.id)
            if not pending:
                del self.invited_to[invitee_id]
        if tell:
            self.hub.send([invitee_id], "LOBBY_INVITE_CLOSED", {"lobby_id": str(lobby.id)})
        return True

    def _expire_invite(self, lobby_id: UUID, invitee_id: UUID, invite: Invite) -> None:
        lobby = self.lobbies.get(lobby_id)
        if lobby is not None and lobby.invites.get(invitee_id) is invite and self._drop_invite(lobby, invitee_id):
            self._update(lobby)

    def _invite_payload(self, lobby: Lobby, invite: Invite) -> dict:
        return {"lobby_id": str(lobby.id), "host": lobby.members[lobby.host_id].user,
                "members": len(lobby.members), "expires_at": invite.expires_at.isoformat()}

    def _update(self, lobby: Lobby) -> None:
        self.hub.send(lobby.members, "LOBBY_UPDATE", lobby.public())

    def close_all(self) -> None:
        for lobby in list(self.lobbies.values()):
            for invite in lobby.invites.values():
                if invite.timer is not None:
                    invite.timer.cancel()
        self.lobbies.clear()
        self.member_of.clear()
        self.invited_to.clear()
