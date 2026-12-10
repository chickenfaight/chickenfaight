"""Match results, points, streaks, and leagues. `record_match` runs once per decided match."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BilcDeviceModel, ChallengeCompletion, Ladder, Match, MatchCategoryScore, MatchParticipant, Model, ModelEndpoint, Rating,
    Topic, Turn, User, UserCosmetic,
)
from app.models.ladder_rating import DEFAULT_ELO
from app.models.match import Phase, ScoreCategory
from app.schemas import Scorecard
from app.services.async_challenges import finish_challenge
from app.services.challenge import CHALLENGE_POINTS
from app.services.leagues import CATALOGUE, PLACEMENT_MATCHES, Tier, next_league, rank, unlocks_through
from app.services.rating import RatingService

FINISH_POINTS = 10
WIN_POINTS = 10
STREAK_BONUS_EVERY = 7
STREAK_BONUS_POINTS = 25
STREAK_GRACE = timedelta(hours=48)


@dataclass(frozen=True)
class MatchReport:
    match_id: UUID
    model_id: UUID | None
    topic_id: UUID | None
    challenge_day: date | None
    sides: dict[UUID, str]  # user_id -> "pro" | "con"
    result: dict             # the MATCH_RESULT payload
    ended_at: datetime
    model_names: dict[UUID, str | None] = field(default_factory=dict)  # user_id -> the model they used
    truncated: frozenset[str] = frozenset()  # "side:phase" of turns trimmed to the length limit
    rating_ladder_slug: str | None = None
    game: str = "Debate"
    rated_surrender: bool = False  # explicit surrender, including when restored from the result journal
    custom: bool = False  # from a custom lobby: saved to history, but no Elo, league, points, or streak
    # Which of each player's own models played: user_id -> device model ID, or -> endpoint ID.
    bilc_models: dict[UUID, UUID] = field(default_factory=dict)
    endpoint_ids: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def scorecard(self) -> Scorecard | None:
        scores = self.result.get("scorecard")
        if scores is None:
            return None
        if self.result.get("status") != "completed" or self.result.get("end_reason") != "judged":
            raise ValueError("Only a completed judged match can have a scorecard")
        return Scorecard.model_validate(scores)


def _result_turns(result: dict) -> list[dict]:
    """The result's turns in order. Results journaled before responses existed carry
    `arguments: { pro, con }`, the two openings."""
    if isinstance(result.get("turns"), list):
        return [turn for turn in result["turns"] if isinstance(turn, dict)
                and turn.get("side") in ("pro", "con") and turn.get("phase") in ("opening", "rebuttal")
                and isinstance(turn.get("content"), str)]
    arguments = result.get("arguments") or {}
    return [{"side": side, "phase": "opening", "content": arguments.get(side) or ""} for side in ("pro", "con")]


def _storable(text: str) -> str:
    """Model output is untrusted, and a NUL byte makes Postgres reject the whole transaction,
    which would cost the players their result and points."""
    return text.replace("\x00", "")


def effective_streak(user: User, now: datetime) -> int:
    """The streak as shown: it lapses to 0 after 48 hours without finishing a match."""
    if user.last_played_at is None or now - user.last_played_at > STREAK_GRACE:
        return 0
    return user.streak


def _finishers(report: MatchReport) -> list[UUID]:
    """Players who finished: both in a judged match, only the winner of a forfeit, nobody in a void."""
    status, winner = report.result["status"], report.result.get("winner")
    if status == "completed":
        return list(report.sides)
    if status == "forfeited":
        return [user for user, side in report.sides.items() if side == winner]
    return []


def _advance_streak(user: User, now: datetime) -> int:
    """Update the streak for a match finished at `now`; returns any streak bonus points."""
    last = user.last_played_at
    if last is not None and now <= last:
        return 0  # Late recovery must not move a newer streak backwards.
    user.last_played_at = now
    if last is None or now - last > STREAK_GRACE:
        user.streak = 1
    elif last.date() < now.date():
        user.streak += 1
        if user.streak % STREAK_BONUS_EVERY == 0:
            return STREAK_BONUS_POINTS
    return 0


@dataclass(frozen=True)
class RatingChange:
    """What a rated result did to one player on the match's ladder (MATCH_RESULT `participants`)."""
    elo_before: int
    elo_after: int
    league_before: Tier | None = None
    league_after: Tier | None = None
    at_risk: bool = False         # below the league's floor once: the next result there demotes
    placement_left: int = 0       # rated matches still to play before the league shows
    unlocks: tuple[str, ...] = ()  # cosmetics this result unlocked, in catalogue order


# By user ID; empty when ratings didn't change.
RatingChanges = dict[UUID, RatingChange]


def _in_catalogue_order(ids) -> tuple[str, ...]:
    order = {item.id: index for index, item in enumerate(CATALOGUE)}
    return tuple(sorted(ids, key=lambda id: order.get(id, len(order))))


async def saved_rating_changes(session: AsyncSession, match_id: UUID, ladder_slug: str | None = None) -> RatingChanges:
    """The rating changes an already committed match recorded. The demotion warning and placement
    count aren't stored per match, so they come from the player's rating as it is now."""
    rows = [row for row in await session.scalars(select(MatchParticipant).where(MatchParticipant.match_id == match_id))
            if row.user_id is not None and row.elo_before is not None and row.elo_after is not None]
    unlocked: dict[UUID, list[str]] = {}
    for unlock in await session.scalars(select(UserCosmetic).where(UserCosmetic.match_id == match_id)):
        unlocked.setdefault(unlock.user_id, []).append(unlock.cosmetic_id)
    ratings = {}
    if ladder_slug is not None and rows:
        ratings = {rating.user_id: rating for rating in await session.scalars(
            select(Rating).join(Ladder, Ladder.id == Rating.ladder_id)
            .where(Ladder.slug == ladder_slug, Rating.user_id.in_([row.user_id for row in rows]))
        )}
    changes = {}
    for row in rows:
        rating = ratings.get(row.user_id)
        changes[row.user_id] = RatingChange(
            row.elo_before, row.elo_after, row.league_before, row.league_after,
            at_risk=bool(rating and rating.league_at_risk),
            placement_left=max(0, PLACEMENT_MATCHES - rating.games_played) if rating else 0,
            unlocks=_in_catalogue_order(unlocked.get(row.user_id, ())),
        )
    return changes


async def apply_league(session: AsyncSession, rating: Rating, ladder: Ladder, match_id: UUID | None) -> tuple[str, ...]:
    """Move the player's league after a rated result (already applied to `rating`), and grant what a
    new peak unlocks. Returns the cosmetics newly unlocked."""
    state = next_league(rating.league, rating.league_at_risk, rating.elo, rating.games_played)
    rating.league, rating.league_at_risk = state.league, state.at_risk
    if state.league is None or rank(state.league) <= rank(rating.peak_league) or ladder.kind not in ("cloud", "byom"):
        return ()
    rating.peak_league = state.league
    ids = unlocks_through(ladder.kind, state.league)
    added = await session.scalars(
        insert(UserCosmetic)
        .values([{"user_id": rating.user_id, "cosmetic_id": id, "match_id": match_id} for id in ids])
        .on_conflict_do_nothing()
        .returning(UserCosmetic.cosmetic_id)
    )
    return _in_catalogue_order(added)


async def record_match(session: AsyncSession, report: MatchReport) -> RatingChanges:
    """Store the result and award points, streaks, and the daily challenge, in one transaction.
    Returns the rating changes, also when the match was already recorded."""
    result = report.result
    changes: RatingChanges = {}
    async with session.begin():
        # A fixed lock order serializes overlapping results and account deletion.
        users = {user.id: user for user in await session.scalars(
            select(User).where(User.id.in_(report.sides)).order_by(User.id).with_for_update()
            .execution_options(populate_existing=True)
        )}
        # Catalog rows can be deleted while a result waits on disk.
        model_id = report.model_id if report.model_id and await session.get(Model, report.model_id) else None
        topic_id = report.topic_id if report.topic_id and await session.get(Topic, report.topic_id) else None
        inserted = await session.scalar(insert(Match).values(
            id=report.match_id, model_id=model_id, topic_id=topic_id, game=report.game,
            status=result["status"], winner_side=result.get("winner"), end_reason=result["end_reason"],
            verdict_reasoning=_storable(result["reason"]) if result.get("reason") else None,
            challenge_day=report.challenge_day, ended_at=report.ended_at, custom=report.custom,
        ).on_conflict_do_nothing(index_elements=[Match.id]).returning(Match.id))
        if inserted is None:
            # Retrying a committed report must not award anything twice.
            return await saved_rating_changes(session, report.match_id, report.rating_ladder_slug)
        if scorecard := report.scorecard:
            session.add_all([
                MatchCategoryScore(
                    match_id=report.match_id,
                    category=ScoreCategory(category),
                    pro_score=scores["pro"],
                    con_score=scores["con"],
                )
                for category, scores in scorecard.model_dump().items()
            ])
        # A player who deleted their account mid-match is saved as the deleted player they now are,
        # so the opponent keeps their result.
        existing = set(users)
        # A model deleted during the match is recorded as unknown rather than failing the result.
        bilc_models = set(await session.scalars(select(BilcDeviceModel.id).where(
            BilcDeviceModel.id.in_(report.bilc_models.values())))) if report.bilc_models else set()
        endpoints = set(await session.scalars(select(ModelEndpoint.id).where(
            ModelEndpoint.id.in_(report.endpoint_ids.values())))) if report.endpoint_ids else set()
        for user_id, side in report.sides.items():
            session.add(MatchParticipant(
                match_id=report.match_id, side=side, user_id=user_id if user_id in existing else None,
                model_name=report.model_names.get(user_id),
                bilc_model_id=model_id if (model_id := report.bilc_models.get(user_id)) in bilc_models else None,
                endpoint_id=endpoint_id if (endpoint_id := report.endpoint_ids.get(user_id)) in endpoints else None,
            ))
        for index, turn in enumerate(_result_turns(result)):
            content = _storable(turn["content"])
            if content.strip():
                session.add(Turn(
                    match_id=report.match_id, index=index, side=turn["side"], phase=Phase(turn["phase"]),
                    content=content, truncated=f"{turn['side']}:{turn['phase']}" in report.truncated,
                ))
        await session.flush()
        # An answered asynchronous challenge ends with its match: its prompt goes, and its author hears.
        topic = await session.get(Topic, topic_id) if topic_id else None
        await finish_challenge(session, report.match_id, result, report.sides, topic.topic if topic else None)
        await session.flush()
        if report.custom:
            return changes  # unranked: history only

        for user_id in _finishers(report):
            # Lock the row: two of this player's matches could finish at the same moment.
            user = users.get(user_id)
            if user is None:  # deleted mid-match
                continue
            user.points += FINISH_POINTS + _advance_streak(user, report.ended_at)
            if report.sides[user_id] == result.get("winner"):
                user.points += WIN_POINTS
            # "Completed in time": the challenge counts only on the day it was for.
            if report.challenge_day is not None and report.challenge_day == report.ended_at.date():
                awarded = await session.scalar(
                    insert(ChallengeCompletion)
                    .values(user_id=user_id, day=report.challenge_day, match_id=report.match_id)
                    .on_conflict_do_nothing()
                    .returning(ChallengeCompletion.user_id)
                )
                if awarded is not None:
                    user.points += CHALLENGE_POINTS

        winner = result.get("winner")
        rated_surrender = (
            report.rated_surrender and result["status"] == "forfeited"
            and result["end_reason"] == "resigned" and winner in report.sides.values()
        )
        if (result["status"] == "completed" or rated_surrender) and report.rating_ladder_slug and len(users) == 2:
            ladder = await session.scalar(select(Ladder).where(Ladder.slug == report.rating_ladder_slug))
            if ladder is None:
                return changes  # A removed ladder cannot receive ratings; keep history and rewards.
            service = RatingService(session)
            starting, leagues = {}, {}
            for user_id in report.sides:
                rating = await service.get_rating(user_id, ladder.id)
                starting[user_id] = rating.elo if rating is not None else DEFAULT_ELO
                leagues[user_id] = rating.league if rating is not None else None
            first, second = report.sides
            for user_id, opponent in ((first, second), (second, first)):
                outcome = "draw" if winner is None else (
                    "win" if report.sides[user_id] == winner else "loss"
                )
                rating = await service.calculate_and_update_elo(
                    user_id, ladder.id, starting[opponent], outcome, ensure_decisive_change=rated_surrender,
                )
                unlocks = await apply_league(session, rating, ladder, report.match_id)
                participant = await session.get(MatchParticipant, (report.match_id, report.sides[user_id]))
                participant.elo_before, participant.elo_after = starting[user_id], rating.elo
                participant.league_before, participant.league_after = leagues[user_id], rating.league
                changes[user_id] = RatingChange(
                    starting[user_id], rating.elo, leagues[user_id], rating.league, rating.league_at_risk,
                    max(0, PLACEMENT_MATCHES - rating.games_played), unlocks,
                )
    return changes


async def completed_challenge(session: AsyncSession, user_id: UUID, day: date) -> bool:
    return await session.get(ChallengeCompletion, (user_id, day)) is not None


async def points_rank(session: AsyncSession, user: User) -> int | None:
    """1-based position by points among tagged players (ties share a rank); None without a tag."""
    if user.tag is None:
        return None
    ahead = await session.scalar(
        select(func.count()).select_from(User).where(User.tag.is_not(None), User.points > user.points)
    )
    return ahead + 1
