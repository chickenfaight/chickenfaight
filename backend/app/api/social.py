"""The social socket (PROTOCOL.md, "WebSocket — social"): one per signed-in tab, carrying presence,
invites, lobby updates, and chat. Clients only send HELLO and heartbeat echoes."""

import asyncio
import json
import time
from contextlib import suppress
from datetime import datetime, timezone
from json import JSONDecodeError
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.auth.dependencies import WebSocketUserIdDependency
from app.db import session as db
from app.models.friend import Friendship
from app.repositories.session import SessionRepository
from app.services.auth_session import hash_token
from app.services.lobbies import LobbyService
from app.services.social import SOCIAL_PROTOCOL_VERSION, SocialHub, SocialSocket, close_quietly

router = APIRouter(prefix="/social", tags=["social"])

HELLO_TIMEOUT = 15
HEARTBEAT_INTERVAL = 15
HEARTBEAT_TIMEOUT = 45


async def connection_state(user_id: UUID, token_hash: str) -> tuple[datetime, list[UUID]] | None:
    # Looked up per call, so a swapped factory (the browser-test server's) applies here too.
    async with db.SessionFactory() as session:
        user_session = await SessionRepository(session).get(token_hash)
        if user_session is None or user_session.user_id != user_id:
            return None
        friends = await session.scalars(select(Friendship.friend_id).where(Friendship.user_id == user_id))
        return user_session.expires_at, list(friends)


async def send_error(websocket: WebSocket, code: str, message: str) -> None:
    await websocket.send_json({"type": "ERROR", "payload": {"code": code, "message": message}})


async def wait_for_hello(websocket: WebSocket) -> bool:
    """True once a valid HELLO arrives; closes the socket on a wrong version or timeout."""
    try:
        async with asyncio.timeout(HELLO_TIMEOUT):
            while True:
                try:
                    message = await websocket.receive_json()
                except (JSONDecodeError, KeyError, UnicodeDecodeError):
                    await send_error(websocket, "BAD_MESSAGE", "Malformed JSON")
                    continue
                payload = message.get("payload") if isinstance(message, dict) else None
                if not isinstance(message, dict) or message.get("type") != "HELLO" or not isinstance(payload, dict):
                    await send_error(websocket, "BAD_MESSAGE", "Send HELLO first.")
                    continue
                version = payload.get("protocol_version")
                if type(version) is not int:
                    await send_error(websocket, "BAD_MESSAGE", "HELLO requires an integer protocol version.")
                    continue
                if version != SOCIAL_PROTOCOL_VERSION:
                    await close_quietly(websocket, 4426, "Unsupported social protocol version")
                    return False
                return True
    except TimeoutError:
        await close_quietly(websocket, 4408, "No HELLO")
        return False


async def receive(websocket: WebSocket, activity: list[float]) -> None:
    while True:
        try:
            message = await websocket.receive_json()
        except (JSONDecodeError, KeyError, UnicodeDecodeError):
            activity[0] = time.monotonic()
            await send_error(websocket, "BAD_MESSAGE", "Malformed JSON")
            continue
        activity[0] = time.monotonic()
        kind = message.get("type") if isinstance(message, dict) else None
        if kind not in ("HEARTBEAT", "HELLO"):
            await send_error(websocket, "UNKNOWN_TYPE" if isinstance(kind, str) else "BAD_MESSAGE",
                             "This socket only takes heartbeats.")


async def heartbeat(socket: SocialSocket, activity: list[float]) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        if time.monotonic() - activity[0] >= HEARTBEAT_TIMEOUT:
            socket.close(4408, "Heartbeat timeout")
            return
        socket.push('{"type": "HEARTBEAT", "payload": {"ts": %f}}' % time.time())


@router.websocket("/ws")
async def social_socket(websocket: WebSocket, user_id: WebSocketUserIdDependency) -> None:
    hub: SocialHub = websocket.app.state.social
    lobbies: LobbyService = websocket.app.state.lobbies
    await websocket.accept()
    if not await wait_for_hello(websocket):
        return

    socket = SocialSocket(user_id, websocket)
    token_hash = hash_token(websocket.session["session_token"])
    # Track before checking the database again, so logout during setup can close this tab.
    hub.track_session(token_hash, socket)
    expiry: asyncio.TimerHandle | None = None
    tasks: list[asyncio.Task] = []
    try:
        state = await connection_state(user_id, token_hash)
        if socket.closed.is_set():
            return
        now = datetime.now(timezone.utc)
        if state is None or state[0] <= now:
            socket.close(4401, "Session ended")
            return
        expires_at, ids = state
        loop = asyncio.get_running_loop()
        session_deadline = loop.time() + (expires_at - now).total_seconds()
        expiry = loop.call_at(session_deadline, socket.close, 4401, "Session ended")
        hub.connect(socket, ids)
        lobby = lobbies.lobby_of(user_id)
        socket.push(json.dumps({"type": "SOCIAL_READY", "payload": {
            "online_friends": [str(friend) for friend in hub.online_friends(user_id)],
            "lobby": lobby.public() if lobby else None,
            "invites": lobbies.pending_invites(user_id),
        }}))

        activity = [time.monotonic()]
        tasks = [asyncio.create_task(task) for task in (
            receive(websocket, activity), heartbeat(socket, activity), socket.send_loop(session_deadline),
            socket.closed.wait())]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            with suppress(WebSocketDisconnect, OSError, TimeoutError, RuntimeError):
                task.result()
    finally:
        if expiry is not None:
            expiry.cancel()
        hub.untrack_session(token_hash, socket)
        hub.disconnect(socket)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await close_quietly(websocket, socket.close_code, socket.close_reason)
