"""The social socket route's handshake (PROTOCOL.md, "WebSocket — social"), with a fake socket."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import WebSocketDisconnect

from app.api import auth, social
from app.services.lobbies import LobbyService
from app.services.social import SocialHub


class FakeSocket:
    def __init__(self, hub, lobbies):
        self.app = SimpleNamespace(state=SimpleNamespace(social=hub, lobbies=lobbies))
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: asyncio.Queue = asyncio.Queue()
        self.closes: list[int] = []
        self.session = {"session_token": str(uuid4())}

    async def accept(self):
        pass

    async def receive_json(self):
        message = await self.inbox.get()
        if message is None:
            raise WebSocketDisconnect(1000)
        return message

    async def send_json(self, message):
        await self.sent.put(message)

    async def send_text(self, text):
        await self.sent.put(json.loads(text))

    async def close(self, code=1000, reason=""):
        self.closes.append(code)


async def test_hello_then_ready_with_online_friends():
    hub = SocialHub()
    lobbies = LobbyService(hub)
    me, friend = uuid4(), uuid4()
    hub.friends[friend] = {me}  # the friend is already online
    socket = FakeSocket(hub, lobbies)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    with patch.object(social, "connection_state", AsyncMock(return_value=(expires_at, [friend]))):
        task = asyncio.create_task(social.social_socket(socket, me))
        await socket.inbox.put({"type": "SUBMIT_PROMPT", "payload": {}})
        assert (await socket.sent.get())["payload"]["code"] == "BAD_MESSAGE"
        await socket.inbox.put({"type": "HELLO", "payload": {"protocol_version": 1}})
        ready = await asyncio.wait_for(socket.sent.get(), 1)
        assert ready == {"type": "SOCIAL_READY", "payload": {
            "online_friends": [str(friend)], "lobby": None, "invites": []}}
        assert hub.is_online(me)
        await socket.inbox.put({"type": "HEARTBEAT", "payload": {"ts": 1}})
        await socket.inbox.put(None)  # the tab closes
        await asyncio.wait_for(task, 1)
    assert me not in hub.sockets
    hub.close_all()


async def test_a_wrong_version_is_closed():
    hub = SocialHub()
    socket = FakeSocket(hub, LobbyService(hub))
    task = asyncio.create_task(social.social_socket(socket, uuid4()))
    await socket.inbox.put({"type": "HELLO", "payload": {"protocol_version": 99}})
    await asyncio.wait_for(task, 1)
    assert socket.closes == [4426] and not hub.sockets


async def test_logout_closes_only_the_ended_session(monkeypatch):
    hub = SocialHub()
    lobbies = LobbyService(hub)
    user_id = uuid4()
    first, second = FakeSocket(hub, lobbies), FakeSocket(hub, lobbies)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    monkeypatch.setattr(social, "connection_state", AsyncMock(return_value=(expires_at, [])))
    tasks = [asyncio.create_task(social.social_socket(socket, user_id)) for socket in (first, second)]
    try:
        for socket in (first, second):
            await socket.inbox.put({"type": "HELLO", "payload": {"protocol_version": 1}})
            assert (await asyncio.wait_for(socket.sent.get(), 1))["type"] == "SOCIAL_READY"

        end = AsyncMock()
        monkeypatch.setattr(auth.SessionService, "end", end)
        token = first.session["session_token"]
        response = await auth.logout(first, None)
        end.assert_awaited_once_with(token)
        assert response.status_code == 204 and not first.session
        await asyncio.wait_for(tasks[0], 1)
        assert first.closes == [4401]

        hub.send([user_id], "LOBBY_CHAT", {})
        assert (await asyncio.wait_for(second.sent.get(), 1))["type"] == "LOBBY_CHAT"
        assert not second.closes
    finally:
        hub.close_all()
        await asyncio.gather(*tasks)
        hub.close_all()  # Clear the offline-grace timer created while disconnecting.


async def test_social_socket_closes_at_session_expiry(monkeypatch):
    hub = SocialHub()
    socket = FakeSocket(hub, LobbyService(hub))

    async def connection_state(user_id, token_hash):
        return datetime.now(timezone.utc) + timedelta(seconds=0.1), []

    monkeypatch.setattr(social, "connection_state", connection_state)
    task = asyncio.create_task(social.social_socket(socket, uuid4()))
    await socket.inbox.put({"type": "HELLO", "payload": {"protocol_version": 1}})
    assert (await asyncio.wait_for(socket.sent.get(), 1))["type"] == "SOCIAL_READY"
    await asyncio.wait_for(task, 1)
    assert socket.closes == [4401] and not hub.session_sockets
    hub.close_all()


async def test_revocation_during_socket_setup_skips_initial_state(monkeypatch):
    hub = SocialHub()
    socket = FakeSocket(hub, LobbyService(hub))
    checking = asyncio.Event()
    checked = asyncio.Event()

    async def connection_state(user_id, token_hash):
        checking.set()
        await checked.wait()
        return datetime.now(timezone.utc) + timedelta(hours=1), []

    monkeypatch.setattr(social, "connection_state", connection_state)
    task = asyncio.create_task(social.social_socket(socket, uuid4()))
    await socket.inbox.put({"type": "HELLO", "payload": {"protocol_version": 1}})
    await asyncio.wait_for(checking.wait(), 1)
    hub.end_session(social.hash_token(socket.session["session_token"]))
    checked.set()
    await asyncio.wait_for(task, 1)
    assert socket.closes == [4401] and socket.sent.empty() and not hub.session_sockets
