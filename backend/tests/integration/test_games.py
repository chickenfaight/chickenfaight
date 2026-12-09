"""Multi-game API, matchmaking isolation, topic filtering, and engine persistence."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.engine.game_engine import GameEngine
from app.engine.game_types import PoemGame, StoryGame
from app.main import app
from app.models import Topic
from app.repositories.topic import TopicRepository
from app.schemas import Verdict
from app.services.arena import BYOM_ARENA_ID
from app.services.matchmaking import Matchmaker
from test_byom_queue import connect, paired_device


async def test_games_endpoint_requires_auth_and_lists_all_games(client, log_in, make_user):
    assert (await client.get("/v1/games")).status_code == 401
    log_in(await make_user("Player_1"))
    response = await client.get("/v1/games")
    assert response.status_code == 200
    games = response.json()
    assert [g["name"] for g in games] == [
        "Debate",
        "Poem",
        "Historical Event Description",
        "Short Story",
        "Movie Summary",
    ]
    assert games[0]["has_positions"] is True
    assert games[1]["has_positions"] is False
    assert games[1]["side_names"] == ["Player 1", "Player 2"]


async def test_queue_rejects_unknown_game_and_non_debate_daily(client, log_in, make_user, make_model, seed_rating):
    user = await make_user("Player_2")
    log_in(user)
    model = await make_model()
    await seed_rating(user, model, 1000)

    bad_game = await client.post("/v1/match/queue", json={"model_id": str(model.id), "game": "Checkers"})
    assert bad_game.status_code == 422
    assert bad_game.json()["code"] == "VALIDATION_ERROR"

    bad_daily = await client.post("/v1/match/queue", json={"model_id": str(model.id), "game": "Poem", "daily": True})
    assert bad_daily.status_code == 422
    assert bad_daily.json()["code"] == "VALIDATION_ERROR"


async def test_queue_accepts_non_debate_game_and_normalizes_case(client, log_in, make_user, make_model, seed_rating):
    user = await make_user("Poet_1")
    log_in(user)
    model = await make_model()
    await seed_rating(user, model, 1100)

    response = await client.post("/v1/match/queue", json={"model_id": str(model.id), "game": "poem"})
    assert response.status_code == 202
    assert app.state.matchmaker.queued_users[user.id] == (model.id, None, "Poem")


async def test_matchmaker_isolates_cloud_quick_and_byom_queues_by_game():
    mm = Matchmaker()
    model_id = uuid4()
    debate_p, poem_p1, poem_p2, quick_poem = (uuid4() for _ in range(4))

    mm.register(debate_p, model_id, 1000, game="Debate")
    mm.register(poem_p1, model_id, 1000, game="Poem")
    with patch("app.services.matchmaking.GameEngine") as engine, patch.object(mm, "start"):
        await mm.match_available_players()
        engine.assert_not_called()

        # Quick Queue for Poem pairs with the waiting Poem player, never Debate.
        mm.register(quick_poem, None, 1000, game="Poem")
        await mm.match_available_players()
        engine.assert_called_once()
        assert set(engine.call_args.args[1]) == {poem_p1, quick_poem}
        assert isinstance(engine.call_args.kwargs["game_type"], PoemGame)
        assert mm.get_status(debate_p) == {"status": "queued"}

        mm.register(poem_p2, model_id, 1000, game="Poem")
        await mm.match_available_players()
        assert engine.call_count == 1

    # Cancel Quick Queue entry before pairing.
    mm.register(poem_p1, None, 1000, game="Short Story")
    mm.cancel(poem_p1)
    assert not mm.randomqueue


async def test_byom_matchmaking_isolates_games(client, log_in, make_user):
    u1, u2, u3 = [await make_user(f"byom_{i}") for i in range(3)]
    d1 = await paired_device(client, log_in, u1)
    d2 = await paired_device(client, log_in, u2)
    d3 = await paired_device(client, log_in, u3)
    for dev, user in ((d1, u1), (d2, u2), (d3, u3)):
        connect(dev, user, "14B")

    log_in(u1)
    assert (await client.post("/v1/match/queue", json={"model_id": str(BYOM_ARENA_ID), "bilc_id": d1, "game": "Debate"})).status_code == 202
    log_in(u2)
    assert (await client.post("/v1/match/queue", json={"model_id": str(BYOM_ARENA_ID), "bilc_id": d2, "game": "Short Story"})).status_code == 202
    log_in(u3)
    assert (await client.post("/v1/match/queue", json={"model_id": str(BYOM_ARENA_ID), "bilc_id": d3, "game": "Short Story"})).status_code == 202

    mm = app.state.matchmaker
    with patch("app.services.matchmaking.GameEngine") as engine, patch.object(mm, "start"):
        mm.match_byom_players()
    engine.assert_called_once()
    assert set(engine.call_args.args[1]) == {u2.id, u3.id}
    assert isinstance(engine.call_args.kwargs["game_type"], StoryGame)
    assert mm.get_status(u1.id) == {"status": "queued"}


async def test_topic_repository_filters_by_game(db_session):
    db_session.add_all([
        Topic(category="Cat", game="Debate", topic="Debate only", pro_position="P", con_position="C"),
        Topic(category="Cat", game="Poem", topic="Poem only", pro_position="", con_position=""),
    ])
    await db_session.commit()
    repo = TopicRepository(db_session)
    for _ in range(5):
        picked = await repo.get_random_active("Poem")
        assert picked is not None and picked.game == "Poem" and picked.topic == "Poem only"


async def test_engine_runs_poem_match_and_history_records_game(client, log_in, make_user, make_model, db_session, seed_rating):
    p1, p2 = await make_user("poet_a"), await make_user("poet_b")
    model = await make_model()
    await seed_rating(p1, model, 1000)
    await seed_rating(p2, model, 1000)
    poem_topic = Topic(category="Nature", game="Poem", topic="Thunderstorm", pro_position="", con_position="")
    db_session.add(poem_topic)
    await db_session.commit()

    class PoemClient:
        calls = []

        def __init__(self, model_name=None):
            self.client = SimpleNamespace(close=AsyncMock())

        async def stream(self, messages, max_tokens):
            PoemClient.calls.append(messages)
            yield "Storm clouds gather."

    match_id = uuid4()
    engine = GameEngine(match_id, (p1.id, p2.id), model.id, game_type=PoemGame())
    engine.both_connected.set()
    for pid in (p1.id, p2.id):
        engine.connections[pid] = SimpleNamespace(send_json=AsyncMock())
        engine.prompts[pid] = "Use vivid imagery."
        engine.prompt_received[pid].set()
    engine.judge_clients = SimpleNamespace(
        judge=AsyncMock(return_value=Verdict(winner="pro", reason="Better imagery.")),
        client=SimpleNamespace(close=AsyncMock()),
    )

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def session_ctx():
        yield db_session

    with (
        patch("app.engine.game_engine.SessionFactory", session_ctx),
        patch("app.engine.game_engine.OpenAIModelClient", PoemClient),
    ):
        await engine.run()

    assert len(PoemClient.calls) == 2
    assert PoemClient.calls[0][1]["content"] == "Write your poem now."
    state_msg = engine.connections[p1.id].send_json.call_args_list[0].args[0]
    assert state_msg["type"] == "MATCH_STATE"
    assert state_msg["payload"]["game"] == "Poem"
    assert state_msg["payload"]["topic"]["game"] == "Poem"

    # Record the match and verify match history exposes `game: "Poem"`.
    from app.services.rewards import MatchReport, record_match
    from datetime import UTC, datetime
    await record_match(db_session, MatchReport(
        match_id=match_id, model_id=model.id, topic_id=poem_topic.id, challenge_day=None,
        sides=dict(engine.sides), result=engine.result, ended_at=datetime.now(UTC),
        model_names=dict(engine.model_names), rating_ladder_slug=f"ladder-{model.id}", game="Poem",
    ))
    log_in(p1)
    [summary] = (await client.get(f"/v1/users/{p1.id}/matches")).json()["items"]
    assert summary["game"] == "Poem"
    detail = (await client.get(f"/v1/matches/{match_id}")).json()
    assert detail["game"] == "Poem"
