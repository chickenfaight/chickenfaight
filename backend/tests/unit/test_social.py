"""Presence and lobby rules held in memory (PROTOCOL.md, "WebSocket — social" and "Custom lobbies")."""
import asyncio
import json
from uuid import uuid4

import pytest

from app.services import lobbies as lobby_rules
from app.services.exceptions import (
    FriendOfflineError,
    LobbyForbiddenError,
    LobbyFullError,
    LobbyNotFoundError,
    LobbyNotReadyError,
)
from app.services.lobbies import LobbyService, ModelPick
from app.services.social import SocialHub, SocialSocket


class Tab(SocialSocket):
    def __init__(self, user_id):
        super().__init__(user_id, websocket=None)

    def received(self) -> list[dict]:
        messages = []
        while not self.queue.empty():
            messages.append(json.loads(self.queue.get_nowait()))
        return messages

    def kinds(self) -> list[str]:
        return [message["type"] for message in self.received()]


def user(name: str) -> dict:
    return {"id": str(uuid4()), "tag": name, "username": None, "avatar_url": None}


def uid(user_: dict):
    from uuid import UUID
    return UUID(user_["id"])


@pytest.fixture
def hub():
    hub = SocialHub()
    hub.OFFLINE_GRACE_SECONDS = 0.01
    yield hub
    hub.close_all()


def connect(hub, user_id, friends=()):
    tab = Tab(user_id)
    hub.connect(tab, friends)
    return tab


# Presence

async def test_only_friends_hear_about_presence(hub):
    alice, bob, carol = uuid4(), uuid4(), uuid4()
    bob_tab = connect(hub, bob, [alice])
    carol_tab = connect(hub, carol)
    alice_tab = connect(hub, alice, [bob])
    assert bob_tab.received() == [{"type": "FRIEND_PRESENCE", "payload": {"user_id": str(alice), "online": True}}]
    assert carol_tab.received() == []
    assert hub.online_friends(alice) == [bob]

    hub.disconnect(alice_tab)
    assert hub.is_online(alice)  # a reload within the grace doesn't flicker
    await asyncio.sleep(0.05)
    assert not hub.is_online(alice)
    assert bob_tab.received() == [{"type": "FRIEND_PRESENCE", "payload": {"user_id": str(alice), "online": False}}]


async def test_a_reload_within_the_grace_stays_online_silently(hub):
    alice, bob = uuid4(), uuid4()
    bob_tab = connect(hub, bob, [alice])
    first = connect(hub, alice, [bob])
    bob_tab.received()
    hub.disconnect(first)
    connect(hub, alice, [bob])
    await asyncio.sleep(0.05)
    assert hub.is_online(alice) and bob_tab.received() == []


def test_a_sixth_tab_closes_the_oldest(hub):
    alice = uuid4()
    tabs = [connect(hub, alice) for _ in range(6)]
    assert tabs[0].closed.is_set() and tabs[0].close_code == 4409
    assert not any(tab.closed.is_set() for tab in tabs[1:])


def test_a_tab_that_falls_behind_is_closed(hub):
    alice = uuid4()
    tab = connect(hub, alice)
    for _ in range(SocialSocket.QUEUE_SIZE + 1):
        hub.send([alice], "PING", {})
    assert tab.closed.is_set() and tab.close_code == 4408


def test_new_friends_learn_each_others_presence(hub):
    alice, bob = uuid4(), uuid4()
    alice_tab, bob_tab = connect(hub, alice), connect(hub, bob)
    hub.friendship_changed(alice, bob, friends=True)
    assert alice_tab.received()[-1]["payload"] == {"user_id": str(bob), "online": True}
    assert hub.online_friends(bob) == [alice]
    hub.friendship_changed(alice, bob, friends=False)
    assert bob_tab.received()[-1]["payload"] == {"user_id": str(alice), "online": False}
    assert hub.online_friends(alice) == []


# Lobbies

@pytest.fixture
def service(hub):
    return LobbyService(hub)


def lobby_of_two(service, hub):
    host, guest = user("host"), user("guest")
    tabs = {name: connect(hub, uid(u)) for name, u in (("host", host), ("guest", guest))}
    lobby = service.create(host)
    service.invite(lobby.id, uid(host), guest)
    service.join(lobby.id, guest, host_id=uid(host))
    return lobby, host, guest, tabs


async def test_invites_need_the_friend_online_and_room(service, hub):
    host = user("host")
    connect(hub, uid(host))
    lobby = service.create(host)
    with pytest.raises(FriendOfflineError):
        service.invite(lobby.id, uid(host), user("offline"))
    for i in range(lobby_rules.MAX_MEMBERS - 1):
        guest = user(f"g{i}")
        connect(hub, uid(guest))
        service.invite(lobby.id, uid(host), guest)
        service.join(lobby.id, guest, host_id=uid(host))
    late = user("late")
    connect(hub, uid(late))
    with pytest.raises(LobbyFullError):
        service.invite(lobby.id, uid(host), late)


async def test_an_invite_expires(service, hub, monkeypatch):
    monkeypatch.setattr(lobby_rules, "INVITE_SECONDS", 0.01)
    host, guest = user("host"), user("guest")
    connect(hub, uid(host))
    guest_tab = connect(hub, uid(guest))
    lobby = service.create(host)
    service.invite(lobby.id, uid(host), guest)
    assert guest_tab.kinds() == ["LOBBY_INVITE"]
    await asyncio.sleep(0.05)
    assert guest_tab.kinds() == ["LOBBY_INVITE_CLOSED"]
    assert lobby.invites == {} and service.pending_invites(uid(guest)) == []
    with pytest.raises(LobbyNotFoundError):
        service.join(lobby.id, guest, host_id=uid(host))


async def test_everyone_sees_changes_and_chat(service, hub):
    lobby, host, guest, tabs = lobby_of_two(service, hub)
    for tab in tabs.values():
        tab.received()
    service.chat(lobby.id, uid(guest), "hello")
    for tab in tabs.values():
        [message] = tab.received()
        assert message["type"] == "LOBBY_CHAT" and message["payload"]["message"]["text"] == "hello"
    service.set_seat(lobby.id, uid(host), 0, uid(guest))
    assert all(tab.kinds() == ["LOBBY_UPDATE"] for tab in tabs.values())


async def test_moving_a_player_between_seats_clears_their_model(service, hub):
    lobby, host, guest, _ = lobby_of_two(service, hub)
    service.set_seat(lobby.id, uid(host), 0, uid(guest))
    service.set_model(lobby.id, uid(guest), ModelPick("cloud", uuid4(), "Cloud"))
    service.set_seat(lobby.id, uid(host), 1, uid(guest))
    assert lobby.seats == [None, uid(guest)] and lobby.models == {}
    with pytest.raises(LobbyForbiddenError):
        service.set_seat(lobby.id, uid(guest), 0, uid(guest))  # only the host seats


async def test_players_in_a_running_match_cant_be_kicked_and_stay_while_offline(service, hub):
    lobby, host, guest, tabs = lobby_of_two(service, hub)
    service.set_seat(lobby.id, uid(host), 0, uid(host))
    service.set_seat(lobby.id, uid(host), 1, uid(guest))
    for player in (host, guest):
        service.set_model(lobby.id, uid(player), ModelPick("cloud", uuid4(), "Cloud"))
    plan = service.plan_start(lobby.id, uid(host))
    match_id = uuid4()
    service.started(plan, match_id)
    with pytest.raises(LobbyNotReadyError):
        service.remove(lobby.id, uid(host), uid(guest))
    hub.disconnect(next(iter(hub.sockets[uid(guest)])))
    await asyncio.sleep(0.05)
    assert uid(guest) in lobby.members  # still playing
    service.match_ended(lobby.id, match_id)
    assert uid(guest) not in lobby.members and lobby.match_id is None


async def test_watchers_are_told_to_stop_when_they_leave_mid_match(service, hub):
    lobby, host, guest, _ = lobby_of_two(service, hub)
    stopped = []
    service.left_during_match = lambda match_id, user_id: stopped.append((match_id, user_id))
    lobby.match_id, lobby.match_players = uuid4(), (uid(host), uuid4())
    assert service.may_watch(lobby.id)(uid(guest))
    assert not service.may_watch(lobby.id)(uid(host))
    service.remove(lobby.id, uid(guest), uid(guest))
    assert stopped == [(lobby.match_id, uid(guest))]
    assert not service.may_watch(lobby.id)(uid(guest))


async def test_an_empty_lobby_closes_and_its_invites_go(service, hub):
    host, invitee = user("host"), user("invitee")
    connect(hub, uid(host))
    invitee_tab = connect(hub, uid(invitee))
    lobby = service.create(host)
    service.invite(lobby.id, uid(host), invitee)
    invitee_tab.received()
    service.remove(lobby.id, uid(host), uid(host))
    assert lobby.id not in service.lobbies
    assert invitee_tab.kinds() == ["LOBBY_INVITE_CLOSED"]
