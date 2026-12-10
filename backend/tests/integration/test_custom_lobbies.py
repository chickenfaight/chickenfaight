"""Custom lobby routes and unranked results (PROTOCOL.md, "Custom lobbies")."""
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.main import app
from app.models import Friendship, Match, ModelEndpoint, Topic
from app.repositories.friend import FriendRepository
from app.repositories.topic import TopicRepository
from app.services.rewards import MatchReport, record_match
from app.models.ladder_rating import CLOUD_LADDER_SLUG

LOBBIES = "/v1/lobbies"


@pytest.fixture
def online():
    """Mark users online the way an open social socket would."""
    def mark(*users):
        for user in users:
            app.state.social.friends.setdefault(user.id, set())
    return mark


async def befriend(db_session, first, second):
    db_session.add_all([Friendship(user_id=first.id, friend_id=second.id),
                        Friendship(user_id=second.id, friend_id=first.id)])
    await db_session.commit()


async def lobby_with_guest(client, log_in, make_user, db_session, online):
    host, guest = await make_user("host_hen"), await make_user("guest_hen")
    await befriend(db_session, host, guest)
    online(host, guest)
    log_in(host)
    lobby = (await client.post(LOBBIES)).json()
    assert (await client.post(f"{LOBBIES}/{lobby['id']}/invites", json={"user_id": str(guest.id)})).status_code == 204
    log_in(guest)
    joined = await client.post(f"{LOBBIES}/{lobby['id']}/join")
    assert joined.status_code == 200
    return host, guest, joined.json()


async def test_a_player_is_in_one_lobby_and_cant_queue_from_it(client, log_in, make_user, make_model):
    host = await make_user("host_hen")
    log_in(host)
    created = await client.post(LOBBIES)
    assert created.status_code == 201
    lobby = created.json()
    assert lobby["host_id"] == str(host.id) and lobby["topic"] == {"kind": "random", "topic_id": None, "topic": None}
    assert (await client.post(LOBBIES)).json()["code"] == "IN_LOBBY"
    model = await make_model()
    queued = await client.post("/v1/match/queue", json={"model_id": str(model.id)})
    assert (queued.status_code, queued.json()["code"]) == (409, "IN_LOBBY")
    assert (await client.get(f"{LOBBIES}/current")).json()["lobby"]["id"] == lobby["id"]


async def test_only_online_friends_can_be_invited(client, log_in, make_user, db_session, online):
    host, friend, stranger = await make_user("host_hen"), await make_user("friend_hen"), await make_user("stranger")
    await befriend(db_session, host, friend)
    log_in(host)
    lobby = (await client.post(LOBBIES)).json()
    url = f"{LOBBIES}/{lobby['id']}/invites"
    assert (await client.post(url, json={"user_id": str(stranger.id)})).status_code == 404
    offline = await client.post(url, json={"user_id": str(friend.id)})
    assert (offline.status_code, offline.json()["code"]) == (409, "FRIEND_OFFLINE")
    online(friend)
    assert (await client.post(url, json={"user_id": str(friend.id)})).status_code == 204
    log_in(friend)
    invites = (await client.get(f"{LOBBIES}/current")).json()["invites"]
    assert [(invite["lobby_id"], invite["host"]["tag"]) for invite in invites] == [(lobby["id"], "host_hen")]
    # An uninvited player can't join.
    log_in(stranger)
    assert (await client.post(f"{LOBBIES}/{lobby['id']}/join")).status_code == 404


async def test_a_block_withdraws_pending_invites_in_both_directions(
        client, log_in, make_user, db_session, online):
    host, friend = await make_user("host_hen"), await make_user("friend_hen")
    await befriend(db_session, host, friend)
    online(host, friend)
    lobby_ids = {}
    for inviter, invitee in ((host, friend), (friend, host)):
        log_in(inviter)
        lobby_id = (await client.post(LOBBIES)).json()["id"]
        lobby_ids[inviter.id] = lobby_id
        invited = await client.post(f"{LOBBIES}/{lobby_id}/invites", json={"user_id": str(invitee.id)})
        assert invited.status_code == 204

    log_in(host)
    assert (await client.put(f"/v1/block/{friend.id}")).status_code == 204
    for inviter, invitee in ((host, friend), (friend, host)):
        log_in(invitee)
        assert (await client.post(f"{LOBBIES}/{lobby_ids[inviter.id]}/join")).status_code == 404
        state = (await client.get(f"{LOBBIES}/current")).json()
        assert state["invites"] == []
        assert state["lobby"]["invited"] == []
        assert state["lobby"]["id"] == lobby_ids[invitee.id]


async def test_join_checks_friendship_even_if_an_invite_is_still_cached(
        client, log_in, make_user, db_session, online):
    host, friend = await make_user("host_hen"), await make_user("friend_hen")
    await befriend(db_session, host, friend)
    online(host, friend)
    log_in(host)
    lobby_id = (await client.post(LOBBIES)).json()["id"]
    assert (await client.post(f"{LOBBIES}/{lobby_id}/invites", json={"user_id": str(friend.id)})).status_code == 204

    # Simulate a committed friendship change before in-memory notification catches up.
    await FriendRepository(db_session).remove_pair(host.id, friend.id)
    await db_session.commit()
    log_in(friend)
    response = await client.post(f"{LOBBIES}/{lobby_id}/join")
    assert (response.status_code, response.json()["code"]) == (404, "NOT_FOUND")
    assert (await client.get(f"{LOBBIES}/current")).json()["lobby"] is None


async def test_only_the_host_kicks_and_a_kicked_player_needs_a_new_invite(client, log_in, make_user, db_session, online):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    assert [m["user"]["id"] for m in lobby["members"]] == [str(host.id), str(guest.id)]
    # The guest can't kick, even by calling the route directly.
    forbidden = await client.delete(f"{LOBBIES}/{lobby['id']}/members/{host.id}")
    assert (forbidden.status_code, forbidden.json()["code"]) == (403, "FORBIDDEN")
    log_in(host)
    assert (await client.delete(f"{LOBBIES}/{lobby['id']}/members/{guest.id}")).status_code == 204
    log_in(guest)
    assert (await client.post(f"{LOBBIES}/{lobby['id']}/join")).status_code == 404
    assert (await client.get(f"{LOBBIES}/current")).json() == {"lobby": None, "invites": []}


async def test_host_passes_to_the_earliest_member_when_the_host_leaves(client, log_in, make_user, db_session, online):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    invitee = await make_user("other_hen")
    await befriend(db_session, host, invitee)
    online(invitee)
    log_in(host)
    assert (await client.post(f"{LOBBIES}/{lobby['id']}/invites", json={"user_id": str(invitee.id)})).status_code == 204
    assert (await client.delete(f"{LOBBIES}/{lobby['id']}/members/{host.id}")).status_code == 204
    log_in(guest)
    current = (await client.get(f"{LOBBIES}/current")).json()["lobby"]
    assert current["host_id"] == str(guest.id) and current["invited"] == []
    log_in(invitee)
    assert (await client.get(f"{LOBBIES}/current")).json()["invites"] == []


async def test_chat_is_capped_and_kept_for_newcomers(client, log_in, make_user, db_session, online):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    url = f"{LOBBIES}/{lobby['id']}/messages"
    too_long = await client.post(url, json={"text": "x" * 301})
    assert (too_long.status_code, too_long.json()["code"]) == (422, "MESSAGE_INVALID")
    assert (await client.post(url, json={"text": "  "})).json()["code"] == "MESSAGE_INVALID"
    assert (await client.post(url, json={"text": " <b>hi</b> "})).status_code == 204
    messages = (await client.get(f"{LOBBIES}/current")).json()["lobby"]["messages"]
    assert [(m["sender"]["id"], m["text"]) for m in messages] == [(str(guest.id), "<b>hi</b>")]


async def test_chat_is_rate_limited(client, log_in, make_user, db_session, online):
    _, _, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    codes = [(await client.post(f"{LOBBIES}/{lobby['id']}/messages", json={"text": f"m{i}"})).status_code
             for i in range(6)]
    assert codes == [204] * 5 + [429]


async def test_custom_topics_are_checked_and_never_listed(client, log_in, make_user, db_session):
    host = await make_user("host_hen")
    log_in(host)
    lobby = (await client.post(LOBBIES)).json()
    url = f"{LOBBIES}/{lobby['id']}"
    blank = await client.patch(url, json={"topic": {"kind": "custom", "topic": "   "}})
    assert (blank.status_code, blank.json()["code"]) == (422, "TOPIC_INVALID")
    rude = await client.patch(url, json={"topic": {"kind": "custom", "topic": "shit happens"}})
    assert rude.json()["code"] == "TOPIC_INVALID"
    set_ = await client.patch(url, json={"topic": {"kind": "custom", "topic": "Is cereal soup?"}})
    assert set_.json()["topic"]["topic"] == {"category": "Custom", "topic": "Is cereal soup?",
                                             "pro_position": "For", "con_position": "Against"}
    db_session.add_all([Topic(category="Food", topic="Pineapple on pizza?", pro_position="Yes", con_position="No"),
                        Topic(category="Custom", topic="Hidden", pro_position="For", con_position="Against",
                              is_active=False, is_custom=True)])
    await db_session.commit()
    listed = (await client.get("/v1/topics", params={"q": "pizza"})).json()["items"]
    assert [topic["topic"] for topic in listed] == ["Pineapple on pizza?"]
    assert "Hidden" not in str((await client.get("/v1/topics", params={"q": "hidden"})).json())


async def test_shuffled_topics_are_a_fresh_random_sample(client, log_in, make_user, db_session):
    log_in(await make_user())
    db_session.add_all([Topic(category="Shuffle", topic=f"Shuffled topic {number}?", pro_position="Yes", con_position="No")
                        for number in range(30)]
                       + [Topic(category="Shuffle", topic="Retired topic?", pro_position="Yes", con_position="No", is_active=False)])
    await db_session.commit()
    params = {"q": "shuffled topic", "limit": 10, "shuffle": "true", "offset": 5}
    samples = [(await client.get("/v1/topics", params=params)).json() for _ in range(5)]
    for sample in samples:
        names = [topic["topic"] for topic in sample["items"]]
        assert len(names) == len(set(names)) == 10 and sample["next_offset"] is None
        assert all(name.startswith("Shuffled topic") for name in names)
    # Five draws of 10 from 30 all coming out the same has odds of about 1 in 10^30.
    assert len({tuple(topic["topic"] for topic in sample["items"]) for sample in samples}) > 1
    everything = (await client.get("/v1/topics", params={"q": "shuffle", "limit": 50, "shuffle": "true"})).json()["items"]
    assert len(everything) == 30 and "Retired topic?" not in str(everything)


async def test_seated_players_pick_their_own_models_and_the_host_starts(
        client, log_in, make_user, make_model, db_session, online, monkeypatch):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    model = await make_model()
    url = f"{LOBBIES}/{lobby['id']}"
    # Nobody is seated, so the guest can't pick a model yet.
    assert (await client.put(f"{url}/model", json={"model_id": str(model.id)})).status_code == 403
    log_in(host)
    assert (await client.put(f"{url}/seats/0", json={"user_id": str(host.id)})).status_code == 200
    assert (await client.put(f"{url}/seats/1", json={"user_id": str(guest.id)})).status_code == 200
    not_ready = await client.post(f"{url}/start")
    assert (not_ready.status_code, not_ready.json()["code"]) == (409, "LOBBY_NOT_READY")
    assert (await client.put(f"{url}/model", json={"model_id": str(model.id)})).status_code == 200
    log_in(guest)
    picked = await client.put(f"{url}/model", json={"model_id": str(model.id)})
    assert picked.json()["seats"][1]["model"] == {"kind": "cloud", "id": str(model.id), "name": "Test model", "chicken": None}
    assert (await client.post(f"{url}/start")).status_code == 403  # only the host starts

    started = []
    monkeypatch.setattr(app.state.matchmaker, "start", started.append)  # never run a real engine here
    log_in(host)
    await client.patch(url, json={"topic": {"kind": "custom", "topic": "Is cereal soup?"}})
    response = await client.post(f"{url}/start")
    assert response.status_code == 202
    [engine] = started
    assert str(engine.match_id) == response.json()["match_id"]
    assert engine.custom and engine.players == (host.id, guest.id)
    assert engine.player_models == {host.id: model.id, guest.id: model.id}
    topic = await db_session.get(Topic, engine.topic_id)
    assert (topic.topic, topic.is_active, topic.is_custom) == ("Is cereal soup?", False, True)
    assert app.state.matchmaker.assignments == {host.id: engine.match_id, guest.id: engine.match_id}
    assert (await client.get(f"{LOBBIES}/current")).json()["lobby"]["match_id"] == str(engine.match_id)
    # The lobby is busy until the match ends, then ready for a rematch.
    assert (await client.post(f"{url}/start")).json()["code"] == "LOBBY_NOT_READY"
    app.state.lobbies.match_ended(engine.lobby_id, engine.match_id)
    assert (await client.get(f"{LOBBIES}/current")).json()["lobby"]["match_id"] is None


async def test_a_custom_result_is_saved_unranked(db_session, make_user, cloud_ladder):
    pro, con = await make_user("pro_hen"), await make_user("con_hen")
    report = MatchReport(match_id=uuid4(), model_id=None, topic_id=None, challenge_day=None,
                         sides={pro.id: "pro", con.id: "con"},
                         result={"status": "completed", "winner": "pro", "end_reason": "judged", "reason": "Because."},
                         ended_at=datetime(2026, 12, 9, 12, tzinfo=UTC), rating_ladder_slug=CLOUD_LADDER_SLUG,
                         custom=True)
    assert await record_match(db_session, report) == {}
    match = await db_session.get(Match, report.match_id)
    assert match.custom and match.status == "completed"
    for user in (pro, con):
        await db_session.refresh(user)
        assert (user.points, user.streak) == (0, 0)


async def saved_endpoint(db_session, user, name="My judge"):
    endpoint = ModelEndpoint(user_id=user.id, name=name, base_url="https://api.example.com/v1", model="judge-model")
    db_session.add(endpoint)
    await db_session.commit()
    return endpoint


async def test_the_host_picks_their_own_endpoint_to_judge(
        client, log_in, make_user, make_model, db_session, online, monkeypatch):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    url = f"{LOBBIES}/{lobby['id']}"
    mine, theirs = await saved_endpoint(db_session, host), await saved_endpoint(db_session, guest, "Guest judge")
    # Only the host chooses, and only one of their own endpoints.
    assert (await client.put(f"{url}/judge", json={"endpoint_id": str(theirs.id)})).status_code == 403
    log_in(host)
    assert (await client.put(f"{url}/judge", json={"endpoint_id": str(theirs.id)})).status_code == 404
    chosen = await client.put(f"{url}/judge", json={"endpoint_id": str(mine.id)})
    assert chosen.status_code == 200
    assert {key: chosen.json()["judge"][key] for key in ("kind", "id", "name")} == {
        "kind": "endpoint", "id": str(mine.id), "name": "My judge"}

    model = await make_model()
    await client.put(f"{url}/seats/0", json={"user_id": str(host.id)})
    await client.put(f"{url}/seats/1", json={"user_id": str(guest.id)})
    await client.put(f"{url}/model", json={"model_id": str(model.id)})
    log_in(guest)
    await client.put(f"{url}/model", json={"model_id": str(model.id)})
    started = []
    monkeypatch.setattr(app.state.matchmaker, "start", started.append)
    log_in(host)
    assert (await client.post(f"{url}/start")).status_code == 202
    [engine] = started
    assert engine.judge_endpoint == (host.id, mine.id)
    app.state.lobbies.match_ended(engine.lobby_id, engine.match_id)

    # Back to the site's judge with null.
    assert (await client.put(f"{url}/judge", json={"endpoint_id": None})).json()["judge"] is None


async def test_a_new_host_doesnt_inherit_the_old_hosts_judge(client, log_in, make_user, db_session, online):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    url = f"{LOBBIES}/{lobby['id']}"
    log_in(host)
    endpoint = await saved_endpoint(db_session, host)
    assert (await client.put(f"{url}/judge", json={"endpoint_id": str(endpoint.id)})).status_code == 200
    assert (await client.delete(f"{url}/members/{host.id}")).status_code == 204
    log_in(guest)
    current = (await client.get(f"{LOBBIES}/current")).json()["lobby"]
    assert current["host_id"] == str(guest.id) and current["judge"] is None


async def test_a_deleted_judge_endpoint_stops_the_start(
        client, log_in, make_user, make_model, db_session, online):
    host, guest, lobby = await lobby_with_guest(client, log_in, make_user, db_session, online)
    url = f"{LOBBIES}/{lobby['id']}"
    model = await make_model()
    log_in(host)
    endpoint = await saved_endpoint(db_session, host)
    await client.put(f"{url}/judge", json={"endpoint_id": str(endpoint.id)})
    await client.put(f"{url}/seats/0", json={"user_id": str(host.id)})
    await client.put(f"{url}/seats/1", json={"user_id": str(guest.id)})
    await client.put(f"{url}/model", json={"model_id": str(model.id)})
    log_in(guest)
    await client.put(f"{url}/model", json={"model_id": str(model.id)})
    await db_session.delete(endpoint)
    await db_session.commit()
    log_in(host)
    response = await client.post(f"{url}/start")
    assert (response.status_code, response.json()["code"]) == (409, "LOBBY_NOT_READY")


async def test_a_random_topic_can_be_any_active_one_and_never_an_inactive_one(db_session):
    active = [Topic(category="Draw", topic=f"Draw {number}?", pro_position="Yes", con_position="No") for number in range(4)]
    db_session.add_all([*active, Topic(category="Draw", topic="Off?", pro_position="Yes", con_position="No", is_active=False)])
    await db_session.commit()
    drawn = {(await TopicRepository(db_session).get_random_active()).topic for _ in range(200)}
    # Missing one of four in 200 fair draws has odds of about 1 in 10^24.
    assert drawn == {topic.topic for topic in active}
