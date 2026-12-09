"""The social socket route's handshake (PROTOCOL.md, "WebSocket — social"), with a fake socket."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import WebSocketDisconnect

from app.api import social
from app.services.lobbies import LobbyService
from app.services.social import SocialHub


class FakeSocket:
    def __init__(self, hub, lobbies):
        self.app = SimpleNamespace(state=SimpleNamespace(social=hub, lobbies=lobbies))
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: asyncio.Queue = asyncio.Queue()
        self.closes: list[int] = []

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
    with patch.object(social, "friend_ids", AsyncMock(return_value=[friend])):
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
