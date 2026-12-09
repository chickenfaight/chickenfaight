from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from app.models import Ladder, Match, Rating
from app.services.match_history import MatchHistoryService
from app.services.result_outbox import ResultOutbox
from app.services.rewards import record_match
from test_result_atomicity import rated_report
from verdict_fixture import SCORECARD


async def test_commit_before_unlink_replays_once(db_session, rated_report, tmp_path):
    value, first, second = rated_report
    value.result["scorecard"] = SCORECARD
    box = ResultOutbox(tmp_path)
    async def write(report):
        await record_match(db_session, report)
    with patch.object(box, '_discard', side_effect=OSError('crash before unlink')):
        assert not await box.record(value, write)
    assert list(tmp_path.glob('*.json'))
    assert await ResultOutbox(tmp_path).record(value, write)
    assert await db_session.scalar(select(func.count()).select_from(Match)) == 1
    assert all(row.games_played == 1 for row in await db_session.scalars(select(Rating)))
    await db_session.refresh(first)
    assert first.points == 70
    assert not list(tmp_path.glob('*.json'))
    saved = await MatchHistoryService(db_session).get_match(first, value.match_id)
    assert saved.scorecard.model_dump() == SCORECARD


async def test_removed_catalog_does_not_poison_recovery(db_session, rated_report, tmp_path):
    value, first, second = rated_report
    value = replace(value, model_id=uuid4(), topic_id=uuid4(), rating_ladder_slug='removed-ladder')
    async def write(report):
        await record_match(db_session, report)
    assert await ResultOutbox(tmp_path).record(value, write)
    saved = await db_session.get(Match, value.match_id)
    assert saved.model_id is None and saved.topic_id is None
    await db_session.refresh(first)
    assert first.points == 70


# Unplaced players, so K is the placement 64. The 2000-rated winner still gains the minimum 15; the
# loser loses the one point a surrender always transfers.
@pytest.mark.parametrize("kind, opponent_elo, gain, loss", [("cloud", 1000, 32, 32), ("byom", 2000, 15, 1)])
async def test_pending_surrender_recovers_rating_once(db_session, rated_report, tmp_path, kind, opponent_elo, gain, loss):
    value, opponent, surrendering = rated_report
    cloud = await db_session.scalar(select(Ladder).where(Ladder.slug == value.rating_ladder_slug))
    byom = await db_session.scalar(select(Ladder).where(Ladder.slug == "byom-arena"))
    ladder, other = (cloud, byom) if kind == "cloud" else (byom, cloud)
    db_session.add_all([
        Rating(user_id=opponent.id, ladder_id=ladder.id, elo=opponent_elo),
        Rating(user_id=surrendering.id, ladder_id=other.id, elo=1234),
    ])
    await db_session.commit()
    value = replace(
        value, model_id=value.model_id if kind == "cloud" else None,
        rating_ladder_slug=ladder.slug, rated_surrender=True,
        result={**value.result, "status": "forfeited", "end_reason": "resigned"},
    )
    expected = {opponent.id: (opponent_elo, opponent_elo + gain), surrendering.id: (1000, 1000 - loss)}

    def elo(changes):
        return {user_id: (change.elo_before, change.elo_after) for user_id, change in changes.items()}

    async def write(report):
        assert elo(await record_match(db_session, report)) == expected

    box = ResultOutbox(tmp_path)
    assert not await box.record(value, AsyncMock(side_effect=OSError("database offline")))
    await ResultOutbox(tmp_path)._flush(write)
    assert elo(await record_match(db_session, value)) == expected

    history = await MatchHistoryService(db_session).get_match(surrendering, value.match_id)
    assert (history.status, history.end_reason, history.outcome) == ("forfeited", "resigned", "loss")
    assert [(p.elo_before, p.elo_after) for p in history.participants] == list(expected.values())
    winner_rating = await db_session.get(Rating, (opponent.id, ladder.id))
    loser_rating = await db_session.get(Rating, (surrendering.id, ladder.id))
    untouched = await db_session.get(Rating, (surrendering.id, other.id))
    assert (winner_rating.games_played, winner_rating.wins, winner_rating.losses) == (1, 1, 0)
    assert (loser_rating.games_played, loser_rating.wins, loser_rating.losses) == (1, 0, 1)
    assert (untouched.elo, untouched.games_played) == (1234, 0)
    await db_session.refresh(opponent)
    await db_session.refresh(surrendering)
    assert (opponent.points, surrendering.points) == (70, 0)
