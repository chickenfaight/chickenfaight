"""Leagues applied to saved results (US9): placement, promotion and its unlocks, the demotion buffer,
voids, replays, and equipping cosmetics."""
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from app.models import MatchParticipant, Rating, UserCosmetic
from app.services.rewards import record_match
from test_rewards import NOON, report

COSMETICS = "/v1/users/me/cosmetics"


def rated(pro, con, winner="pro", minutes=0, **result):
    r = report(pro, con, winner=winner, when=NOON + timedelta(minutes=minutes))
    return replace(r, rating_ladder_slug="cloud-arena", result={**r.result, **result})


async def rating_of(db_session, user, ladder):
    rating = await db_session.get(Rating, (user.id, ladder.id), populate_existing=True)
    await db_session.commit()
    return rating


async def test_league_shows_after_three_placement_matches(db_session, make_user, cloud_ladder):
    pro, con = await make_user("placer"), await make_user("partner")
    for game in range(2):
        changes = await record_match(db_session, rated(pro, con, minutes=game))
        assert changes[pro.id].league_after is None and changes[pro.id].placement_left == 2 - game
    changes = await record_match(db_session, rated(pro, con, minutes=3))
    # Three placement wins at K = 64 against a falling opponent: 1000 → 1032 → 1058 → 1080.
    assert (changes[pro.id].elo_after, changes[pro.id].league_before, changes[pro.id].league_after) == (1080, None, "gold")
    assert (changes[con.id].elo_after, changes[con.id].league_after) == (920, "bronze")
    assert "title.cloud.gold" in changes[pro.id].unlocks and "frame.gold.aura" in changes[pro.id].unlocks
    assert "title.cloud.platinum" not in changes[pro.id].unlocks
    rating = await rating_of(db_session, pro, cloud_ladder)
    assert (rating.league, rating.peak_league) == ("gold", "gold")


async def test_demotion_waits_one_game_and_unlocks_are_kept(db_session, make_user, cloud_ladder):
    pro, con = await make_user("falling"), await make_user("rising")
    db_session.add_all([
        Rating(user_id=pro.id, ladder_id=cloud_ladder.id, elo=1055, games_played=10, league="gold", peak_league="gold"),
        Rating(user_id=con.id, ladder_id=cloud_ladder.id, elo=1055, games_played=10, league="gold", peak_league="gold"),
    ])
    db_session.add(UserCosmetic(user_id=pro.id, cosmetic_id="frame.gold.band"))
    await db_session.commit()

    first = await record_match(db_session, rated(pro, con, winner="con"))
    assert (first[pro.id].league_after, first[pro.id].at_risk) == ("gold", True)  # warned
    second = await record_match(db_session, rated(pro, con, winner="con", minutes=1))
    assert (second[pro.id].league_before, second[pro.id].league_after, second[pro.id].at_risk) == ("gold", "silver", False)
    rating = await rating_of(db_session, pro, cloud_ladder)
    assert (rating.league, rating.peak_league) == ("silver", "gold")
    owned = set(await db_session.scalars(select(UserCosmetic.cosmetic_id).where(UserCosmetic.user_id == pro.id)))
    assert "frame.gold.band" in owned
    rows = {row.user_id: row for row in await db_session.scalars(
        select(MatchParticipant).where(MatchParticipant.user_id == pro.id))}
    assert {(row.league_before, row.league_after) for row in rows.values()} <= {("gold", "gold"), ("gold", "silver")}


async def test_a_void_leaves_the_league_alone(db_session, make_user, cloud_ladder):
    pro, con = await make_user("void_a"), await make_user("void_b")
    db_session.add(Rating(user_id=pro.id, ladder_id=cloud_ladder.id, elo=1060, games_played=5, league="gold", league_at_risk=True))
    await db_session.commit()
    changes = await record_match(db_session, rated(pro, con, winner=None, status="voided", end_reason="model_failure"))
    assert changes == {}
    rating = await rating_of(db_session, pro, cloud_ladder)
    assert (rating.elo, rating.league, rating.league_at_risk) == (1060, "gold", True)


async def test_a_replay_reports_the_same_league_change_and_unlocks(db_session, make_user, cloud_ladder):
    pro, con = await make_user("replay_a"), await make_user("replay_b")
    db_session.add(Rating(user_id=pro.id, ladder_id=cloud_ladder.id, elo=1140, games_played=8, league="gold", peak_league="gold"))
    await db_session.commit()
    r = rated(pro, con)
    first = await record_match(db_session, r)
    assert (first[pro.id].league_before, first[pro.id].league_after) == ("gold", "platinum")
    assert {"title.cloud.platinum", "frame.platinum.band", "frame.platinum.crest", "frame.platinum.aura"} <= set(first[pro.id].unlocks)
    assert await record_match(db_session, r) == first


async def test_cosmetics_list_and_equip(client, log_in, make_user, db_session):
    user = await make_user("dresser")
    log_in(user)
    listed = (await client.get(COSMETICS)).json()
    owned = [item["id"] for item in listed["items"] if item["owned"]]
    assert len(owned) == 12 and (listed["title"], listed["frame"]) == (None, None)
    gold = next(item for item in listed["items"] if item["id"] == "title.cloud.gold")
    assert gold == {"id": "title.cloud.gold", "kind": "title", "name": "Gold Debater", "tier": "gold", "ladder": "cloud", "owned": False}

    for body in ({"title": "title.cloud.gold"}, {"frame": "title.rookie"}, {"title": "nope"}):
        response = await client.put(COSMETICS, json=body)
        assert response.status_code == 422 and response.json()["code"] == "COSMETIC_NOT_OWNED"
    assert (await client.put(COSMETICS, json={})).status_code == 422

    db_session.add(UserCosmetic(user_id=user.id, cosmetic_id="title.cloud.gold"))
    await db_session.commit()
    response = await client.put(COSMETICS, json={"title": "title.cloud.gold", "frame": "frame.ember"})
    assert response.status_code == 200 and (response.json()["title"], response.json()["frame"]) == ("title.cloud.gold", "frame.ember")
    log_in(await make_user("viewer"))
    profile = (await client.get("/v1/users/by-tag/dresser")).json()
    assert (profile["title"], profile["frame"]) == ("Gold Debater", "frame.ember")
    log_in(user)
    response = await client.put(COSMETICS, json={"title": None})
    assert (response.json()["title"], response.json()["frame"]) == (None, "frame.ember")
