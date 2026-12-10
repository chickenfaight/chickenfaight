"""Asynchronous challenges against the test database: storing, answering, expiring, recording, the
routes, notifications, and the matchmaker's part (PROTOCOL.md, "Asynchronous challenges")."""
import time
from dataclasses import replace
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.engine.async_engine import AsyncGuestEngine, AsyncHostEngine
from app.main import app
from app.models import AsyncChallenge, Notification, Topic, UserBlock
from app.models.ladder_rating import CLOUD_LADDER_SLUG
from app.services import async_challenges, prompt_secrets
from app.services.async_challenges import AsyncChallengeService
from app.services.exceptions import AsyncInPlayError
from app.services.matchmaking import ASYNC_GUEST_AFTER, ASYNC_OFFER_AFTER, CLOUD_KEY
from app.services.rewards import MatchReport, record_match

ASYNC = "/v1/match/async"


@pytest.fixture
async def topic(db_session):
    row = Topic(category="Food", topic="Should cities fund urban farms?",
                pro_position="Cities should fund urban farms.", con_position="Cities should not fund urban farms.")
    db_session.add(row)
    await db_session.commit()
    return row


@pytest.fixture
def post(db_session, topic):
    async def post(user, model, side="pro", prompt="Argue from farm statistics.", age=timedelta(0)):
        challenge_id = uuid4()
        await AsyncChallengeService(db_session).post(
            challenge_id=challenge_id, user_id=user.id, model_id=model.id, topic_id=topic.id, side=side, prompt=prompt)
        challenge = await db_session.get(AsyncChallenge, challenge_id)
        challenge.created_at = datetime.now(UTC) - age  # now() is fixed inside the test's transaction
        await db_session.commit()
        return challenge
    return post


@asynccontextmanager
async def same_session(session):
    yield session


async def notifications_of(db_session, user):
    return list(await db_session.scalars(select(Notification).where(Notification.user_id == user.id)))


# The service.

async def test_post_stores_the_prompt_encrypted_and_read_own_hides_it(db_session, make_user, make_model, post):
    author, model = await make_user("author"), await make_model()
    challenge = await post(author, model, prompt="Argue from farm statistics.")
    assert b"farm statistics" not in challenge.prompt_encrypted
    assert prompt_secrets.decrypt(challenge.prompt_encrypted, challenge_id=challenge.id, user_id=author.id) == "Argue from farm statistics."
    assert challenge.expires_at - datetime.now(UTC) > timedelta(hours=11, minutes=59)
    read = await AsyncChallengeService(db_session).read_own(author.id)
    assert (read.id, read.side, read.status, read.model_display_name) == (challenge.id, "pro", "waiting", "Test model")
    assert "prompt" not in read.model_dump()


async def test_claim_takes_the_oldest_answerable_challenge(db_session, make_user, make_model, post):
    model, inactive = await make_model(), await make_model(is_active=False)
    oldest, blocker, newest, stale_model, guest = [await make_user(tag) for tag in ("oldest", "blocker", "newest", "stale", "guest")]
    blocked = await post(blocker, model, age=timedelta(hours=3))  # its author blocked the guest
    await post(stale_model, inactive, age=timedelta(hours=2))
    first = await post(oldest, model, age=timedelta(hours=1))
    second = await post(newest, model)
    db_session.add(UserBlock(user_id=blocker.id, blocked_id=guest.id))
    await db_session.commit()

    service = AsyncChallengeService(db_session)
    claim = await service.claim_for(guest.id)
    assert (claim.id, claim.host, claim.side, claim.prompt) == (first.id, oldest.id, "pro", "Argue from farm statistics.")
    await db_session.refresh(first)
    assert (first.status, first.claimed_by) == ("in_play", guest.id)
    await db_session.commit()
    # Someone the blocker didn't block may answer theirs; the claimed one is in play; nobody answers
    # their own, and the inactive model's waits for nothing.
    assert (await service.claim_for(oldest.id)).id == blocked.id
    assert await service.claim_for(newest.id) is None
    assert (await service.claim_for(guest.id)).id == second.id


async def test_claim_skips_expired_challenges(db_session, make_user, make_model, post):
    challenge = await post(await make_user("author"), await make_model())
    challenge.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert await AsyncChallengeService(db_session).claim_for((await make_user("guest")).id) is None


async def test_withdraw_and_release(db_session, make_user, make_model, post):
    author, guest = await make_user("author"), await make_user("guest")
    service = AsyncChallengeService(db_session)
    challenge = await post(author, await make_model())
    claim = await service.claim_for(guest.id)
    with pytest.raises(AsyncInPlayError):
        await service.withdraw(author.id)
    await service.release(claim.id)
    await db_session.refresh(challenge)
    assert (challenge.status, challenge.claimed_by, challenge.claimed_at) == ("waiting", None, None)
    await service.withdraw(author.id)
    assert await service.get_own(author.id) is None
    await service.withdraw(author.id)  # nothing left: still fine


async def test_sweep_expires_and_gives_up_on_interrupted_challenges(db_session, make_user, make_model, post, topic):
    model = await make_model()
    expired_author, stuck_author, running_author, fresh_author = [await make_user(tag) for tag in ("expired", "stuck", "running", "fresh")]
    expired = await post(expired_author, model)
    stuck = await post(stuck_author, model)
    running = await post(running_author, model)
    await post(fresh_author, model)
    expired.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    for challenge in (stuck, running):
        challenge.status, challenge.claimed_at = "in_play", datetime.now(UTC) - async_challenges.STALE_CLAIM - timedelta(seconds=1)
    await db_session.commit()

    assert await AsyncChallengeService(db_session).sweep(running={running.id}) == 2
    remaining = set(await db_session.scalars(select(AsyncChallenge.user_id)))
    assert remaining == {running_author.id, fresh_author.id}
    [gone] = await notifications_of(db_session, expired_author)
    assert (gone.kind, gone.topic, gone.match_id) == ("async_expired", topic.topic, None)
    [interrupted] = await notifications_of(db_session, stuck_author)
    assert interrupted.kind == "async_interrupted"


async def test_an_unreadable_prompt_is_given_up(db_session, make_user, make_model, post, monkeypatch):
    author = await make_user("author")
    await post(author, await make_model())
    monkeypatch.setattr(prompt_secrets, "settings", replace(prompt_secrets.settings, session_secret="rotated"))
    guest = await make_user("guest")
    assert await AsyncChallengeService(db_session).claim_for(guest.id) is None
    assert await AsyncChallengeService(db_session).get_own(author.id) is None
    assert [n.kind for n in await notifications_of(db_session, author)] == ["async_interrupted"]


# Recording the answering match.

@pytest.mark.parametrize(("winner", "status", "outcome"), [("pro", "completed", "win"), ("con", "completed", "loss"), (None, "voided", "void")])
async def test_recording_the_match_deletes_the_challenge_and_notifies_its_author(
    db_session, make_user, make_model, post, topic, cloud_ladder, winner, status, outcome,
):
    author, guest, model = await make_user("author"), await make_user("guest"), await make_model()
    challenge = await post(author, model, side="pro")
    report = MatchReport(
        match_id=challenge.id, model_id=model.id, topic_id=topic.id, challenge_day=None,
        sides={author.id: "pro", guest.id: "con"}, ended_at=datetime.now(UTC), rating_ladder_slug=CLOUD_LADDER_SLUG,
        result={"winner": winner, "status": status, "end_reason": "judged" if winner else "judge_failure",
                "reason": "Reasons.", "turns": []},
    )
    changes = await record_match(db_session, report)
    assert await db_session.get(AsyncChallenge, challenge.id) is None
    [note] = await notifications_of(db_session, author)
    assert (note.kind, note.match_id, note.outcome, note.topic, note.read_at) == ("async_result", challenge.id, outcome, topic.topic, None)
    assert await notifications_of(db_session, guest) == []
    assert (author.id in changes) == (status == "completed")
    await db_session.commit()
    await record_match(db_session, report)  # a replay notifies nobody twice
    assert len(await notifications_of(db_session, author)) == 1


# Routes.

def queue_for(user, model, waited: float, mode_daily=False):
    """Put the user in the Cloud queue as if they joined `waited` seconds ago."""
    matchmaker = app.state.matchmaker
    matchmaker.register(user.id, model.id, 1000, None, model_display_name="Test model")
    entry = matchmaker.queued_users[user.id]
    entry.joined_at -= waited
    key = entry.key
    matchmaker.queues[key] = [(uid, joined - waited if uid == user.id else joined, elo) for uid, joined, elo in matchmaker.queues[key]]


async def test_posting_needs_two_minutes_in_a_cloud_queue(client, log_in, make_user, make_model, cloud_ladder):
    user, model = await make_user("poster"), await make_model()
    log_in(user)
    assert (await client.post(ASYNC)).json()["code"] == "ASYNC_NOT_AVAILABLE"
    queue_for(user, model, waited=ASYNC_OFFER_AFTER - 5)
    status = (await client.get("/v1/match/status")).json()
    assert datetime.fromisoformat(status["queue"]["async_available_at"]) > datetime.now(UTC)
    response = await client.post(ASYNC)
    assert (response.status_code, response.json()["code"]) == (409, "ASYNC_NOT_AVAILABLE")


async def test_posting_leaves_the_queue_for_a_one_player_match(client, log_in, make_user, make_model, cloud_ladder):
    user, model = await make_user("poster"), await make_model()
    log_in(user)
    queue_for(user, model, waited=ASYNC_OFFER_AFTER + 1)
    with patch.object(type(app.state.matchmaker), "start") as start:
        response = await client.post(ASYNC)
    assert response.status_code == 202
    engine = start.call_args.args[0]
    assert isinstance(engine, AsyncHostEngine)
    assert (engine.players, engine.player_models) == ((user.id,), {user.id: model.id})
    assert response.json() == {"status": "matched", "match_id": str(engine.match_id)}
    assert user.id not in app.state.matchmaker.queued_users
    assert app.state.matchmaker.queues[CLOUD_KEY] == []


async def test_daily_and_byom_queues_cannot_post(client, log_in, make_user, make_model, cloud_ladder):
    user, model = await make_user("poster"), await make_model()
    log_in(user)
    app.state.matchmaker.register(user.id, model.id, 1000, datetime.now(UTC).date())
    app.state.matchmaker.queued_users[user.id].joined_at -= ASYNC_OFFER_AFTER + 1
    assert (await client.get("/v1/match/status")).json()["queue"]["async_available_at"] is None
    assert (await client.post(ASYNC)).json()["code"] == "ASYNC_NOT_AVAILABLE"


async def test_one_waiting_challenge_per_player(client, log_in, make_user, make_model, post, cloud_ladder):
    user, model = await make_user("poster"), await make_model()
    await post(user, model)
    log_in(user)
    queue_for(user, model, waited=ASYNC_OFFER_AFTER + 1)
    response = await client.post(ASYNC)
    assert (response.status_code, response.json()["code"]) == (409, "ASYNC_ALREADY_PENDING")
    assert user.id in app.state.matchmaker.queued_users  # still queued


async def test_reading_and_withdrawing_your_own_challenge(client, log_in, make_user, make_model, post, db_session):
    author, other = await make_user("author"), await make_user("other")
    challenge = await post(author, await make_model(), side="con")
    log_in(other)
    assert (await client.get(ASYNC)).json() == {"challenge": None}
    assert (await client.delete(ASYNC)).status_code == 204  # someone else's is untouched
    log_in(author)
    body = (await client.get(ASYNC)).json()["challenge"]
    assert (body["id"], body["side"], body["status"], body["topic"]["topic"]) == (str(challenge.id), "con", "waiting", "Should cities fund urban farms?")
    assert "prompt" not in str(body).lower().replace("pro_position", "")
    challenge.status = "in_play"
    await db_session.commit()
    response = await client.delete(ASYNC)
    assert (response.status_code, response.json()["code"]) == (409, "ASYNC_IN_PLAY")
    challenge.status = "waiting"
    await db_session.commit()
    assert (await client.delete(ASYNC)).status_code == 204
    assert (await client.get(ASYNC)).json() == {"challenge": None}


async def test_notifications_are_private_counted_and_marked_read(client, log_in, make_user, db_session):
    owner, other = await make_user("owner"), await make_user("other")
    mine = [Notification(user_id=owner.id, kind="async_expired", topic=f"Topic {i}") for i in range(3)]
    theirs = Notification(user_id=other.id, kind="async_expired")
    db_session.add_all([*mine, theirs])
    await db_session.commit()
    log_in(owner)
    assert (await client.get("/v1/notifications/unread-count")).json() == {"count": 3}
    page = (await client.get("/v1/notifications", params={"limit": 2})).json()
    assert (len(page["items"]), page["next_offset"]) == (2, 2)
    assert {item["read"] for item in page["items"]} == {False}
    assert str(theirs.id) not in str(page)
    assert (await client.post("/v1/notifications/read", json={"ids": [str(mine[0].id), str(theirs.id)]})).status_code == 204
    assert (await client.get("/v1/notifications/unread-count")).json() == {"count": 2}
    await db_session.refresh(theirs)
    assert theirs.read_at is None
    await client.post("/v1/notifications/read", json={})
    assert (await client.get("/v1/notifications/unread-count")).json() == {"count": 0}
    assert (await client.post("/v1/notifications/read", json={"ids": [str(uuid4())] * 51})).status_code == 422


# The matchmaker.

async def test_a_lone_queued_player_answers_a_challenge(client, make_user, make_model, post, db_session):
    author, guest, model, own_model = await make_user("author"), await make_user("guest"), await make_model(), await make_model()
    challenge = await post(author, model)
    matchmaker = app.state.matchmaker
    queue_for(guest, own_model, waited=ASYNC_GUEST_AFTER - 2)
    with (patch("app.services.matchmaking.SessionFactory", lambda: same_session(db_session)),
          patch.object(type(matchmaker), "start") as start):
        await matchmaker.match_async_guests()
        start.assert_not_called()  # a live opponent may still come
        entry = matchmaker.queued_users[guest.id]
        entry.joined_at -= 3
        matchmaker.queues[CLOUD_KEY] = [(guest.id, entry.joined_at, 1000)]
        await matchmaker.match_async_guests()
    engine = start.call_args.args[0]
    assert isinstance(engine, AsyncGuestEngine)
    assert (engine.match_id, engine.sides, engine.player_models) == (
        challenge.id, {author.id: "pro", guest.id: "con"}, {author.id: model.id, guest.id: own_model.id})
    assert matchmaker.assignments == {guest.id: challenge.id}  # the author isn't held by this match
    assert guest.id not in matchmaker.queued_users


async def test_players_who_can_pair_live_answer_no_challenge(client, make_user, make_model, post, db_session):
    await post(await make_user("author"), await make_model())
    first, second, model = await make_user("first"), await make_user("second"), await make_model()
    matchmaker = app.state.matchmaker
    queue_for(first, model, waited=60)
    matchmaker.randomqueue.append((second.id, time.time() - 60))
    assert matchmaker.lone_async_guest() is None
    matchmaker.randomqueue.clear()
    assert matchmaker.lone_async_guest() == first.id
