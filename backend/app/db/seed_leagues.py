"""Development only: fill the leagues with players to look at.

Adds two players per tier (one placed by each ladder), with their ratings, unlocked cosmetics, and an
equipped title and frame, and makes each of them friends with every existing player. Also makes
`--champion <tag>` (default `evil_gamer`) a Champion on both ladders with everything unlocked.
Running it again updates the same players. Refuses to run unless APP_ENV=development.

    uv run python -m app.db.seed_leagues [--champion TAG]
"""
import argparse
import asyncio
import sys

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Friendship, Ladder, Rating, User, UserCosmetic
from app.models.ladder_rating import BYOM_LADDER_SLUG, CLOUD_LADDER_SLUG
from app.services.leagues import CATALOGUE, Tier, tier_for, unlocks_through

# (tag, display name, cloud Elo, BYOM Elo, how they're dressed: title kind and frame style)
PLAYERS = (
    ("eggbert", "Eggbert", 880, 990, "starter", "plain"),
    ("shellshock", "Shell Shock", 905, 870, "tier", "band"),
    ("peeper", "Little Peeper", 960, 1080, "tier", "crest"),
    ("chickpea", "Chick Pea", 1010, 940, "starter", "aura"),
    ("henrietta", "Henrietta", 1075, 1160, "tier", "aura"),
    ("goldie_lox", "Goldie Lox", 1120, 1010, "tier", "crest"),
    ("roostervelt", "Roostervelt", 1170, 1260, "tier", "band"),
    ("cocky_doodle", "Cocky Doodle", 1220, 1100, "tier", "aura"),
    ("hawkward", "Hawkward", 1280, 1405, "tier", "crest"),
    ("talon_ted", "Talon Ted", 1350, 1190, "tier", "aura"),
    ("eagle_eyed", "Eagle Eyed", 1430, 1300, "tier", "aura"),
    ("sky_sovereign", "Sky Sovereign", 1490, 1455, "tier", "crest"),
)
CHAMPION_ELO = {CLOUD_LADDER_SLUG: 1462, BYOM_LADDER_SLUG: 1418}


def record(elo: int, games: int) -> tuple[int, int]:
    """Wins and losses roughly matching an Elo, for display."""
    wins = max(0, min(games, round(games / 2 + (elo - 1000) / 25)))
    return wins, games - wins


async def ladders(session: AsyncSession) -> dict[str, Ladder]:
    rows = {ladder.slug: ladder for ladder in await session.scalars(
        select(Ladder).where(Ladder.slug.in_((CLOUD_LADDER_SLUG, BYOM_LADDER_SLUG))))}
    if len(rows) != 2:
        raise SystemExit("Both ladders are needed first: run `uv run python -m app.db.seed_ladders`.")
    return rows


async def set_rating(session: AsyncSession, user: User, ladder: Ladder, elo: int, games: int, *,
                     warned_in: Tier | None = None) -> Tier:
    """`warned_in`: the player is still in that higher league, one result from being demoted."""
    league = warned_in or tier_for(elo)
    at_risk = warned_in is not None
    peak = league
    wins, losses = record(elo, games)
    values = dict(elo=elo, games_played=games, wins=wins, losses=losses, league=league,
                  league_at_risk=at_risk, peak_league=peak)
    await session.execute(
        insert(Rating).values(user_id=user.id, ladder_id=ladder.id, **values)
        .on_conflict_do_update(index_elements=[Rating.user_id, Rating.ladder_id], set_=values)
    )
    ids = unlocks_through(ladder.kind, peak)
    await session.execute(insert(UserCosmetic).values(
        [{"user_id": user.id, "cosmetic_id": id} for id in ids]).on_conflict_do_nothing())
    return league


async def seed(session: AsyncSession, champion_tag: str) -> list[str]:
    notes = []
    async with session.begin():
        by_slug = await ladders(session)
        seeded = []
        for index, (tag, name, cloud_elo, byom_elo, title_kind, frame_style) in enumerate(PLAYERS):
            user = await session.scalar(select(User).where(func.lower(User.tag) == tag))
            if user is None:
                user = User(tag=tag, username=name, points=40 * (index + 1), streak=index % 5)
                session.add(user)
                await session.flush()
            user.username = name
            # Every fourth player dropped below their league's floor once: one more result there demotes.
            tiers = list(Tier)
            earned = tier_for(cloud_elo)
            warned = tiers[tiers.index(earned) + 1] if index % 4 == 3 and earned is not Tier.CHAMPION else None
            cloud = await set_rating(session, user, by_slug[CLOUD_LADDER_SLUG], cloud_elo, 18 + index, warned_in=warned)
            await set_rating(session, user, by_slug[BYOM_LADDER_SLUG], byom_elo, 6 + index)
            user.title_id = (f"title.cloud.{cloud.value}" if title_kind == "tier"
                             else ("title.rookie", "title.wordsmith")[index % 2])
            user.frame_id = f"frame.{cloud.value}.{frame_style}" if frame_style != "plain" else "frame.ember"
            seeded.append(user)
        notes.append(f"Seeded {len(seeded)} league players.")

        champion = await session.scalar(select(User).where(func.lower(User.tag) == champion_tag.lower()))
        if champion is None:
            notes.append(f"No player has the tag {champion_tag!r}; skipped the champion.")
        else:
            for slug, elo in CHAMPION_ELO.items():
                await set_rating(session, champion, by_slug[slug], elo, 42)
            await session.execute(insert(UserCosmetic).values(
                [{"user_id": champion.id, "cosmetic_id": item.id} for item in CATALOGUE if item.tier is not None]
            ).on_conflict_do_nothing())
            champion.title_id, champion.frame_id = "title.cloud.champion", "frame.champion.aura"
            notes.append(f"{champion.tag} is a Champion on both ladders with every title and frame.")

        # Friends with everyone already here: two rows per friendship, one each way.
        seeded_ids = {user.id for user in seeded}
        others = [user_id for user_id in await session.scalars(select(User.id).where(User.tag.is_not(None)))
                  if user_id not in seeded_ids]
        pairs = [(a, b) for a in seeded_ids for b in others] + [(b, a) for a in seeded_ids for b in others]
        if pairs:
            await session.execute(insert(Friendship).values(
                [{"user_id": a, "friend_id": b} for a, b in pairs]).on_conflict_do_nothing())
        notes.append(f"Made them friends with {len(others)} existing player(s).")
    return notes


async def main(champion_tag: str) -> None:
    if settings.app_env != "development":
        raise SystemExit("seed_leagues only runs with APP_ENV=development.")
    from app.db.session import SessionFactory, engine

    try:
        async with SessionFactory() as session:
            for note in await seed(session, champion_tag):
                print(note)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--champion", default="evil_gamer", help="tag to make a Champion (default: evil_gamer)")
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main(args.champion))
