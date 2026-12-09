import pytest
from datetime import UTC, datetime
from uuid import uuid4
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import set_committed_value

from app.config import settings
from app.main import app
from app.models import Ladder, Rating, User
from app.models.match import MatchCategoryScore, ScoreCategory
from app.schemas import GoogleIdentity
from app.services.exceptions import TagAlreadySetError
from app.services.matchmaking import CLOUD_KEY
from app.services.rewards import MatchReport, record_match
from app.services.user import UserService

SET_TAG = "/v1/users/me/tag"
PATCH_ME = "/v1/users/me"
AVAILABILITY = "/v1/users/tag-availability"


async def count_with_tag(db_session, tag: str) -> int:
    statement = select(func.count()).where(func.lower(User.tag) == tag.lower())
    return await db_session.scalar(statement)


# PATCH /v1/users/me

async def test_new_user_has_no_tag(client, log_in, make_user):
    user = await make_user()
    log_in(user)
    response = await client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["tag"] is None


async def test_set_tag(client, log_in, make_user, db_session):
    user = await make_user()
    log_in(user)
    response = await client.put(SET_TAG, json={"tag": "Rooster_42"})
    assert response.status_code == 200
    assert response.json()["tag"] == "Rooster_42"
    assert response.json()["id"] == str(user.id)
    await db_session.refresh(user)
    assert user.tag == "Rooster_42"


async def test_set_tag_requires_auth(client):
    response = await client.put(SET_TAG, json={"tag": "Rooster_42"})
    assert response.status_code == 401


@pytest.mark.parametrize("tag", ["ab", "a" * 25, "has space", "dash-ed", "émile"])
async def test_invalid_format_is_rejected(client, log_in, make_user, tag):
    log_in(await make_user())
    response = await client.put(SET_TAG, json={"tag": tag})
    assert response.status_code == 422
    assert response.json()["code"] == "TAG_INVALID"


@pytest.mark.parametrize("body", [{}, {"tag": None}, {"tag": 123}, {"tag": "x" * 65}])
async def test_malformed_body_is_rejected(client, log_in, make_user, body):
    log_in(await make_user())
    response = await client.put(SET_TAG, json=body)
    assert response.status_code == 422


async def test_profane_tag_is_rejected(client, log_in, make_user):
    user = await make_user()
    log_in(user)
    response = await client.put(SET_TAG, json={"tag": "big_sh1t"})
    assert response.status_code == 422
    assert response.json()["code"] == "TAG_NOT_ALLOWED"
    assert user.tag is None


@pytest.mark.parametrize("attempt", ["taken_tag", "TAKEN_TAG", "Taken_Tag"])
async def test_taken_tag_is_rejected_case_insensitively(client, log_in, make_user, db_session, attempt):
    await make_user("taken_tag")
    log_in(await make_user())
    response = await client.put(SET_TAG, json={"tag": attempt})
    assert response.status_code == 409
    assert response.json() == {"code": "TAG_TAKEN", "detail": "That tag is already taken."}
    assert await count_with_tag(db_session, "taken_tag") == 1


@pytest.mark.parametrize("attempt", ["new_tag", "first_tag", "FIRST_TAG"])
async def test_tag_cannot_be_changed(client, log_in, make_user, db_session, attempt):
    user = await make_user()
    log_in(user)
    assert (await client.put(SET_TAG, json={"tag": "first_tag"})).status_code == 200

    response = await client.put(SET_TAG, json={"tag": attempt})
    assert response.status_code == 409
    assert response.json()["code"] == "TAG_ALREADY_SET"
    await db_session.refresh(user)
    assert user.tag == "first_tag"


async def test_already_set_wins_over_invalid_input(client, log_in, make_user):
    log_in(await make_user("first_tag"))
    response = await client.put(SET_TAG, json={"tag": "no"})
    assert response.status_code == 409
    assert response.json()["code"] == "TAG_ALREADY_SET"


async def test_concurrent_claims_set_only_one_tag(db_session, make_user):
    """A stale user object (loaded before another request set the tag) still can't overwrite it."""
    user = await make_user()
    await UserService(db_session).claim_tag(user, "winner")
    set_committed_value(user, "tag", None)  # stale copy, not a pending write
    with pytest.raises(TagAlreadySetError):
        await UserService(db_session).claim_tag(user, "loser")
    await db_session.refresh(user)
    assert user.tag == "winner"


async def test_sign_in_does_not_change_tag(db_session, make_user):
    user = await make_user("kept_tag")
    identity = GoogleIdentity(sub=user.google_sub, email="new@example.com", email_verified=True, name="Other Name")
    signed_in = await UserService(db_session).sign_in_with_google(identity)
    assert signed_in.id == user.id
    assert signed_in.tag == "kept_tag"


async def test_database_enforces_case_insensitive_uniqueness(db_session, make_user):
    await make_user("Unique_Tag")
    with pytest.raises(IntegrityError):
        await make_user("unique_tag")


# GET /v1/users/tag-availability

async def test_availability_requires_auth(client):
    response = await client.get(AVAILABILITY, params={"tag": "anything"})
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("tag", "code"),
    [("free_tag", None), ("TAKEN_tag", "TAG_TAKEN"), ("ab", "TAG_INVALID"),
     ("bad space", "TAG_INVALID"), ("fuckyou", "TAG_NOT_ALLOWED")],
)
async def test_availability(client, log_in, make_user, tag, code):
    await make_user("taken_tag")
    log_in(await make_user())
    response = await client.get(AVAILABILITY, params={"tag": tag})
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is (code is None)
    assert body["code"] == code
    assert (body["detail"] is None) is (code is None)


async def test_availability_rejects_oversized_query(client, log_in, make_user):
    log_in(await make_user())
    response = await client.get(AVAILABILITY, params={"tag": "x" * 65})
    assert response.status_code == 422


# Matchmaking requires a tag

async def test_queue_requires_tag(client, log_in, make_user):
    user = await make_user()
    log_in(user)
    response = await client.post("/v1/match/queue", json={"model_id": str(uuid4())})
    assert response.status_code == 403
    assert response.json()["code"] == "TAG_REQUIRED"
    assert (await client.get("/v1/match/status")).json() == {"status": "none"}


async def test_queue_allowed_with_tag(client, log_in, make_user, make_model, seed_rating, db_session):
    user = await make_user("queuer")
    log_in(user)
    model = await make_model()
    await seed_rating(user, model, 1234)
    # Another model plays on the same cloud ladder; the BYOM ladder's rating doesn't count here.
    byom = await db_session.scalar(select(Ladder).where(Ladder.slug == "byom-arena"))
    db_session.add(Rating(user_id=user.id, ladder_id=byom.id, elo=1800))
    await db_session.commit()
    other = await make_model()
    response = await client.post("/v1/match/queue", json={"model_id": str(model.id)})
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    [(queued_user, _, elo)] = app.state.matchmaker.queues[CLOUD_KEY]
    assert (queued_user, elo) == (user.id, 1234)
    app.state.matchmaker.cancel(user.id)
    assert (await client.post("/v1/match/queue", json={"model_id": str(other.id)})).status_code == 202
    assert app.state.matchmaker.queues[CLOUD_KEY][0][2] == 1234
    assert app.state.matchmaker.queued_users[user.id].model_id == other.id


@pytest.mark.parametrize("has_ladder", [True, False])
async def test_queue_for_unrated_user(client, log_in, make_user, make_model, db_session, has_ladder):
    user = await make_user("newplayer")
    log_in(user)
    model = await make_model()
    if not has_ladder:
        await db_session.execute(delete(Ladder).where(Ladder.slug == "cloud-arena"))
        await db_session.commit()

    response = await client.post("/v1/match/queue", json={"model_id": str(model.id)})
    if has_ladder:
        assert response.status_code == 202
        [(queued_user, _, elo)] = app.state.matchmaker.queues[CLOUD_KEY]
        assert (queued_user, elo) == (user.id, 1000)
    else:
        assert response.status_code == 404
        assert user.id not in app.state.matchmaker.queued_users



async def test_patch_is_allowed_by_cors(client):
    response = await client.options(PATCH_ME, headers={
        "Origin": settings.frontend_url,
        "Access-Control-Request-Method": "PATCH",
    })
    assert response.status_code == 200
    assert "PATCH" in response.headers["access-control-allow-methods"]


# GET /v1/users/by-tag/{tag}

PROFILE = "/v1/users/by-tag/"
SEARCH = "/v1/users/search"


async def test_profile_by_tag(client, log_in, make_user, db_session):
    target = await make_user("Rooster_42")
    target.email = "secret@example.com"
    target.avatar_url = "https://lh3.googleusercontent.com/a/pic"
    await db_session.commit()
    log_in(await make_user("viewer"))
    response = await client.get(PROFILE + "rooster_42")
    assert response.status_code == 200
    assert response.json() == {
        "id": str(target.id),
        "tag": "Rooster_42",
        "username": None,
        "avatar_url": "https://lh3.googleusercontent.com/a/pic",
        "ratings": [],
        "read_blocked": False,
        "is_friend": False,
        "friend_request": None,
        "is_blocked": False,
        "points": 0,
        "streak": 0,
        "rank": 1,
        "score_averages": None,
        "title": None,
        "frame": None,
        "models": [],
    }
    assert "secret@example.com" not in response.text


async def save_profile_match(session, pro, con, *, scorecard=None, model_id=None,
                             status="completed", end_reason="judged"):
    result = {
        "status": status, "end_reason": end_reason, "reason": "The match ended.",
        "winner": None if status == "voided" else "con",
    }
    if scorecard is not None:
        result["scorecard"] = {
            category.value: {"pro": pro_score, "con": con_score}
            for category, (pro_score, con_score) in zip(ScoreCategory, scorecard, strict=True)
        }
    match_id = uuid4()
    await record_match(session, MatchReport(
        match_id=match_id, model_id=model_id, topic_id=None, challenge_day=None,
        sides={pro.id: "pro", con.id: "con"}, result=result, ended_at=datetime.now(UTC),
    ))
    return match_id


async def test_profile_averages_the_players_scores_across_matches(client, log_in, make_user,
                                                                 make_model, db_session):
    player = await make_user("score_player")
    opponent = await make_user("score_opponent")
    viewer = await make_user("score_viewer")
    cloud_model = await make_model()
    await save_profile_match(db_session, player, opponent, model_id=cloud_model.id,
                             scorecard=[(5, 1), (1, 4), (0, 5), (3, 0)])
    await save_profile_match(db_session, opponent, player,
                             scorecard=[(0, 2), (1, 5), (4, 1), (2, 2)])
    await save_profile_match(db_session, player, opponent, status="forfeited", end_reason="resigned")
    await save_profile_match(db_session, player, opponent, status="voided", end_reason="judge_failure")
    await save_profile_match(db_session, player, opponent)  # a legacy verdict
    partial = await save_profile_match(db_session, player, opponent)
    db_session.add(MatchCategoryScore(match_id=partial, category=ScoreCategory.ARGUMENT_QUALITY,
                                     pro_score=5, con_score=5))
    await db_session.commit()

    log_in(viewer)
    response = await client.get(PROFILE + player.tag)
    assert response.status_code == 200
    assert response.json()["score_averages"] == {
        "match_count": 2,
        "total": 9.5,
        "categories": {
            "argument_quality": 3.5,
            "support_for_claims": 3.0,
            "weighing_and_persuasiveness": 0.5,
            "clarity_and_structure": 2.5,
        },
    }
    assert (await client.get(PROFILE + viewer.tag)).json()["score_averages"] is None

    log_in(player)
    assert (await client.put(f"/v1/block/{viewer.id}")).status_code == 204
    log_in(viewer)
    blocked_profile = (await client.get(PROFILE + player.tag)).json()
    assert blocked_profile["read_blocked"] is True
    assert blocked_profile["score_averages"] is None


async def test_profile_requires_auth(client, make_user):
    await make_user("Rooster_42")
    response = await client.get(PROFILE + "Rooster_42")
    assert response.status_code == 401


async def test_profile_of_unknown_tag_is_not_found(client, log_in, make_user):
    log_in(await make_user("viewer"))
    response = await client.get(PROFILE + "nobody_here")
    assert response.status_code == 404
    assert response.json() == {"code": "NOT_FOUND", "detail": "No player has that tag."}


async def test_profile_tag_too_long_is_rejected(client, log_in, make_user):
    log_in(await make_user("viewer"))
    response = await client.get(PROFILE + "x" * 65)
    assert response.status_code == 422


# GET /v1/users/search

async def search_tags(client, **params) -> list[str]:
    response = await client.get(SEARCH, params=params)
    assert response.status_code == 200
    return [item["tag"] for item in response.json()["items"]]


async def test_search_ranks_exact_then_prefix_then_contains_then_fuzzy(client, log_in, make_user):
    for tag in ["the_rooster", "roosterking", "Rooster", "roostre_99", "unrelated"]:
        await make_user(tag)
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="ROOSTER") == ["Rooster", "roosterking", "the_rooster", "roostre_99"]


async def named(make_user, db_session, tag, username):
    user = await make_user(tag)
    user.username = username
    await db_session.commit()
    return user


async def test_search_finds_usernames_ignoring_case(client, log_in, make_user, db_session):
    await named(make_user, db_session, "hen_1", "Captain Cluck")
    await make_user("unrelated")
    log_in(await make_user("viewer"))
    for query in ["captain cluck", "CAPTAIN", "cluck", "aptain cl"]:
        assert await search_tags(client, q=query) == ["hen_1"]


async def test_search_tolerates_username_typos(client, log_in, make_user, db_session):
    await named(make_user, db_session, "hen_1", "Rooster Prime")
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="roostr") == ["hen_1"]


async def test_search_ranks_tags_and_usernames_together(client, log_in, make_user, db_session):
    await named(make_user, db_session, "hen_contains", "the rooster")
    await named(make_user, db_session, "hen_prefix", "roosterking")
    await named(make_user, db_session, "hen_exact", "ROOSTER")
    await make_user("roosters")  # a prefix on the tag, and no username: a null mustn't sort first
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="rooster") == ["hen_exact", "roosters", "hen_prefix", "hen_contains"]


async def test_an_exact_tag_beats_someone_using_it_as_their_username(client, log_in, make_user, db_session):
    await named(make_user, db_session, "impostor", "real_hen")
    await make_user("real_hen")
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="real_hen") == ["real_hen", "impostor"]


async def test_search_skips_a_matching_username_without_a_tag(client, log_in, make_user, db_session):
    await named(make_user, db_session, None, "Captain Cluck")
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="captain") == []


async def test_search_treats_wildcards_in_a_username_query_literally(client, log_in, make_user, db_session):
    await named(make_user, db_session, "hen_1", "Captain Cluck")
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="c%k") == []


async def test_search_tolerates_typos(client, log_in, make_user):
    await make_user("Rooster_42")
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="roostr") == ["Rooster_42"]


async def test_search_returns_only_public_fields(client, log_in, make_user, db_session):
    target = await make_user("Rooster_42")
    target.email = "secret@example.com"
    await db_session.commit()
    log_in(await make_user("viewer"))
    response = await client.get(SEARCH, params={"q": "rooster"})
    assert response.json() == {
        "items": [{"id": str(target.id), "tag": "Rooster_42", "username": None, "avatar_url": None}],
        "next_offset": None,
    }


async def test_search_skips_users_without_a_tag(client, log_in, make_user):
    await make_user()
    log_in(await make_user("viewer"))
    assert await search_tags(client, q="a") == []


@pytest.mark.parametrize("query", ["nobody_matches_this", "   ", "%", "_"])
async def test_search_without_matches_is_empty(client, log_in, make_user, query):
    await make_user("Rooster")
    log_in(await make_user("viewer"))
    response = await client.get(SEARCH, params={"q": query})
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_offset": None}


async def test_search_paginates(client, log_in, make_user):
    for i in range(5):
        await make_user(f"hen_{i}")
    log_in(await make_user("viewer"))
    first = (await client.get(SEARCH, params={"q": "hen_", "limit": 2})).json()
    assert [item["tag"] for item in first["items"]] == ["hen_0", "hen_1"]
    assert first["next_offset"] == 2
    last = (await client.get(SEARCH, params={"q": "hen_", "limit": 2, "offset": 4})).json()
    assert [item["tag"] for item in last["items"]] == ["hen_4"]
    assert last["next_offset"] is None


async def test_search_is_rate_limited_per_user(client, log_in, make_user):
    viewer = await make_user("viewer")
    log_in(viewer)
    for _ in range(20):
        assert (await client.get(SEARCH, params={"q": "a"})).status_code == 200
    response = await client.get(SEARCH, params={"q": "a"})
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert int(response.headers["retry-after"]) >= 1
    # Another user's budget is separate.
    log_in(await make_user("other"))
    assert (await client.get(SEARCH, params={"q": "a"})).status_code == 200


async def test_profile_lookups_are_rate_limited(client, log_in, make_user):
    await make_user("Rooster_42")
    log_in(await make_user("viewer"))
    statuses = [(await client.get(PROFILE + "rooster_42")).status_code for _ in range(21)]
    assert statuses == [200] * 20 + [429]


async def test_search_requires_auth(client):
    response = await client.get(SEARCH, params={"q": "rooster"})
    assert response.status_code == 401


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": "x" * 65}, {"q": "a", "limit": 0},
                                    {"q": "a", "limit": 51}, {"q": "a", "offset": -1}])
async def test_search_rejects_invalid_params(client, log_in, make_user, params):
    log_in(await make_user("viewer"))
    response = await client.get(SEARCH, params=params)
    assert response.status_code == 422


# PATCH /v1/users/me

async def test_change_username_any_number_of_times(client, log_in, make_user, db_session):
    user = await make_user("Rooster_42")
    log_in(user)
    for name in ["Captain Cluck", "  Hen Solo  "]:
        response = await client.patch(PATCH_ME, json={"username": name})
        assert response.status_code == 200
        assert response.json()["username"] == name.strip()
    await db_session.refresh(user)
    assert (user.username, user.tag) == ("Hen Solo", "Rooster_42")  # the tag never changes


async def test_usernames_need_not_be_unique(client, log_in, make_user):
    for tag in ["first_hen", "second_hen"]:
        log_in(await make_user(tag))
        assert (await client.patch(PATCH_ME, json={"username": "Henrietta"})).status_code == 200


@pytest.mark.parametrize("name", ["", "   ", "x" * 33, "zero\u200bwidth", "tab\tbed"])
async def test_invalid_username_is_rejected(client, log_in, make_user, name):
    log_in(await make_user("Rooster_42"))
    response = await client.patch(PATCH_ME, json={"username": name})
    assert response.status_code == 422
    assert response.json()["code"] == "USERNAME_INVALID"


async def test_profane_username_is_rejected(client, log_in, make_user):
    log_in(await make_user("Rooster_42"))
    response = await client.patch(PATCH_ME, json={"username": "big shit"})
    assert response.status_code == 422
    assert response.json()["code"] == "USERNAME_NOT_ALLOWED"


async def test_change_username_requires_auth(client):
    assert (await client.patch(PATCH_ME, json={"username": "Hen"})).status_code == 401


async def test_change_email_is_private_and_persists_after_google_sign_in(client, log_in, make_user, db_session):
    user = await make_user("Rooster_42")
    identity = GoogleIdentity(sub=user.google_sub, email="google@example.com", email_verified=True)
    log_in(user)
    response = await client.patch(PATCH_ME, json={"email": "new@example.com", "username": "Hen Solo"})
    assert response.status_code == 200
    assert response.json()["email"] == "new@example.com"
    assert response.json()["username"] == "Hen Solo"

    await UserService(db_session).sign_in_with_google(identity)
    assert (await client.get("/auth/me")).json()["email"] == "new@example.com"
    log_in(await make_user("another_player"))
    assert "email" not in (await client.get(PROFILE + "Rooster_42")).json()

    log_in(user)
    response = await client.patch(PATCH_ME, json={"email": None})
    assert response.status_code == 200
    assert response.json()["username"] == "Hen Solo"
    await UserService(db_session).sign_in_with_google(identity)
    assert (await client.get("/auth/me")).json()["email"] is None


@pytest.mark.parametrize("body", [{}, {"username": None}, {"email": "invalid", "username": "Hen Solo"}])
async def test_invalid_account_update_does_not_change_user(client, log_in, make_user, body):
    log_in(await make_user("Rooster_42"))
    assert (await client.patch(PATCH_ME, json=body)).status_code == 422
    assert (await client.get("/auth/me")).json()["username"] is None


async def test_profile_and_search_show_username(client, log_in, make_user):
    viewer = await make_user("viewer")
    target = await make_user("Rooster_42")
    log_in(target)
    await client.patch(PATCH_ME, json={"username": "Captain Cluck"})
    log_in(viewer)
    assert (await client.get(PROFILE + "rooster_42")).json()["username"] == "Captain Cluck"
    items = (await client.get(SEARCH, params={"q": "rooster"})).json()["items"]
    assert items[0]["username"] == "Captain Cluck"
