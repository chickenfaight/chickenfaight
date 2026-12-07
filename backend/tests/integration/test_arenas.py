from uuid import uuid4

import pytest

from app.db.seed_models import read_arena_model_order
from app.repositories.arena import ArenaRepository
from app.services.arena import BYOM_ARENA_ID, ArenaService


async def test_active_arena_lookup_filters_by_id_and_status(db_session, make_model):
    active = await make_model()
    other = await make_model()
    inactive = await make_model(is_active=False)
    repository = ArenaRepository(db_session)
    assert await repository.get_active_arena(active.id) is active
    assert await repository.get_active_arena(other.id) is other
    assert await repository.get_active_arena(inactive.id) is None
    assert await repository.get_active_arena(uuid4()) is None


@pytest.mark.parametrize('inactive', [False, True])
async def test_queue_rejects_unknown_or_inactive_model(client, log_in, make_user, make_model, inactive):
    log_in(await make_user('ArenaPlayer'))
    model_id = (await make_model(is_active=False)).id if inactive else uuid4()
    response = await client.post('/v1/match/queue', json={'model_id': str(model_id)})
    assert response.status_code == 404
    assert response.json()['code'] == 'NOT_FOUND'
    assert (await client.get('/v1/match/status')).json() == {'status': 'none'}


async def test_quick_queue_catalogue_requires_active_model_and_cloud_ladder(db_session, make_model):
    from app.models import Ladder
    from sqlalchemy import select

    playable = await make_model()
    inactive_model = await make_model(is_active=False)
    ladder = await db_session.scalar(select(Ladder).where(Ladder.slug == "cloud-arena"))
    ids = await ArenaRepository(db_session).get_queueable_model_ids()
    await db_session.commit()
    assert playable.id in ids and inactive_model.id not in ids
    # Every cloud model plays on the one cloud ladder, so none is queueable without it.
    ladder.is_active = False
    await db_session.commit()
    assert await ArenaRepository(db_session).get_queueable_model_ids() == []


async def test_arenas_follow_the_allowlist_order_with_byom_last(db_session, make_model):
    first, second = read_arena_model_order()[:2]
    unlisted, later, default = await make_model(), await make_model(), await make_model()
    later.api_model_id, default.api_model_id = second, first
    await db_session.flush()
    arenas = await ArenaService(db_session).list_active()
    ours = [arena.id for arena in arenas if arena.id in {unlisted.id, later.id, default.id}]
    # The first listed model is every client's default arena; unlisted models come after listed ones.
    assert ours == [default.id, later.id, unlisted.id]
    assert arenas[0].id == default.id and arenas[-1].id == BYOM_ARENA_ID
