"""The social socket's server side (PROTOCOL.md, "WebSocket — social"): who is online, and pushing
presence, invites, lobby updates, and chat to the right tabs.

Everything lives in this process's memory, like matchmaking: presence costs no database reads after
a user's friend IDs are loaded once when they come online. Each message is serialized once and
queued on every receiving socket; a socket that falls too far behind is closed instead of slowing
the sender.
"""

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from contextlib import suppress
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

SOCIAL_PROTOCOL_VERSION = 1


class SocialSocket:
    """One open tab: a bounded outgoing queue drained by its own sender task."""

    QUEUE_SIZE = 256
    SEND_TIMEOUT = 5

    def __init__(self, user_id: UUID, websocket: WebSocket):
        self.user_id = user_id
        self.websocket = websocket
        self.queue: asyncio.Queue[str] = asyncio.Queue(self.QUEUE_SIZE)
        self.closed = asyncio.Event()
        self.close_code = 1000
        self.close_reason = ""

    def push(self, text: str) -> None:
        if self.closed.is_set():
            return
        try:
            self.queue.put_nowait(text)
        except asyncio.QueueFull:
            self.close(4408, "Too far behind")

    def close(self, code: int, reason: str) -> None:
        if not self.closed.is_set():
            self.close_code, self.close_reason = code, reason
            self.closed.set()

    async def send_loop(self, session_deadline: float) -> None:
        loop = asyncio.get_running_loop()
        while True:
            text = await self.queue.get()
            if loop.time() >= session_deadline:
                self.close(4401, "Session ended")
            if self.closed.is_set():
                return
            async with asyncio.timeout(self.SEND_TIMEOUT):
                await self.websocket.send_text(text)


class SocialHub:
    MAX_SOCKETS = 5
    OFFLINE_GRACE_SECONDS = 10.0

    def __init__(self) -> None:
        self.sockets: dict[UUID, list[SocialSocket]] = {}  # oldest first
        # Track sessions before the route checks them again, including while the tab is not yet online.
        self.session_sockets: dict[str, set[SocialSocket]] = {}
        # Friend IDs of everyone online (or within the offline grace), kept current by `friendship_changed`.
        self.friends: dict[UUID, set[UUID]] = {}
        self.going_offline: dict[UUID, asyncio.TimerHandle] = {}
        # Called with a user ID once they are really offline (after the grace); lobbies use it.
        self.offline_listeners: list[Callable[[UUID], None]] = []

    def track_session(self, token_hash: str, socket: SocialSocket) -> None:
        self.session_sockets.setdefault(token_hash, set()).add(socket)

    def untrack_session(self, token_hash: str, socket: SocialSocket) -> None:
        sockets = self.session_sockets[token_hash]
        sockets.remove(socket)
        if not sockets:
            del self.session_sockets[token_hash]

    def end_session(self, token_hash: str) -> None:
        for socket in self.session_sockets.get(token_hash, ()):
            socket.close(4401, "Session ended")

    # Presence

    def is_online(self, user_id: UUID) -> bool:
        """Online, or offline for less than the grace, so a reload doesn't flicker."""
        return user_id in self.friends

    def online_friends(self, user_id: UUID) -> list[UUID]:
        return [friend for friend in self.friends.get(user_id, ()) if friend in self.friends]

    def connect(self, socket: SocialSocket, friend_ids: Iterable[UUID]) -> None:
        """Register a tab that sent HELLO. `friend_ids` is the user's friend list from the database,
        used only if they weren't already online."""
        user_id = socket.user_id
        if (timer := self.going_offline.pop(user_id, None)) is not None:
            timer.cancel()
        sockets = self.sockets.setdefault(user_id, [])
        sockets.append(socket)
        while len(sockets) > self.MAX_SOCKETS:
            sockets.pop(0).close(4409, "Replaced by a newer tab")
        if user_id not in self.friends:
            self.friends[user_id] = set(friend_ids)
            self._tell_friends(user_id, online=True)

    def disconnect(self, socket: SocialSocket) -> None:
        user_id = socket.user_id
        sockets = self.sockets.get(user_id)
        if sockets is None or socket not in sockets:
            return
        sockets.remove(socket)
        if sockets:
            return
        del self.sockets[user_id]
        if user_id in self.friends and user_id not in self.going_offline:
            loop = asyncio.get_running_loop()
            self.going_offline[user_id] = loop.call_later(self.OFFLINE_GRACE_SECONDS, self._go_offline, user_id)

    def _go_offline(self, user_id: UUID) -> None:
        self.going_offline.pop(user_id, None)
        if user_id in self.sockets or user_id not in self.friends:
            return
        self._tell_friends(user_id, online=False)
        del self.friends[user_id]
        for listener in self.offline_listeners:
            try:
                listener(user_id)
            except Exception:
                logger.exception("An offline listener failed")

    def _tell_friends(self, user_id: UUID, *, online: bool) -> None:
        self.send(self.online_friends(user_id), "FRIEND_PRESENCE", {"user_id": str(user_id), "online": online})

    def friendship_changed(self, first: UUID, second: UUID, *, friends: bool) -> None:
        """Keep the in-memory friend sets current, and tell each the other's presence."""
        for user_id, other in ((first, second), (second, first)):
            known = self.friends.get(user_id)
            if known is None:
                continue
            if friends:
                known.add(other)
            else:
                known.discard(other)
            # A new friend learns whether the other is online; an ended friendship shows them offline.
            self.send([user_id], "FRIEND_PRESENCE",
                      {"user_id": str(other), "online": friends and self.is_online(other)})

    def forget(self, user_id: UUID) -> None:
        """An account was deleted: drop it from presence at once and close its tabs."""
        for socket in self.sockets.pop(user_id, []):
            socket.close(4403, "Account deleted")
        if (timer := self.going_offline.pop(user_id, None)) is not None:
            timer.cancel()
        if user_id in self.friends:
            self._tell_friends(user_id, online=False)
            del self.friends[user_id]
        for known in self.friends.values():
            known.discard(user_id)

    # Delivery

    def send(self, user_ids: Iterable[UUID], kind: str, payload: dict) -> None:
        """Queue one message for every open tab of these users; serialized once."""
        text: str | None = None
        for user_id in user_ids:
            for socket in self.sockets.get(user_id, ()):
                if text is None:
                    text = json.dumps({"type": kind, "payload": payload}, default=str)
                socket.push(text)

    def close_all(self) -> None:
        for sockets in (*self.sockets.values(), *self.session_sockets.values()):
            for socket in sockets:
                socket.close(1001, "Server shutting down")
        for timer in self.going_offline.values():
            timer.cancel()
        self.going_offline.clear()


async def close_quietly(websocket: WebSocket, code: int, reason: str = "") -> None:
    with suppress(TimeoutError, WebSocketDisconnect, OSError, RuntimeError):
        async with asyncio.timeout(3):
            await websocket.close(code=code, reason=reason)
