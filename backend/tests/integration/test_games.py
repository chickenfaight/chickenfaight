"""Multi-game API, matchmaking isolation, topic filtering, and engine persistence."""
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.engine.game_engine import GameEngine
from app.engine.game_types import PoemGame, StoryGame
from app.main import app
from app.models import Topic
from app.repositories.topic import TopicRepository
from app.schemas.verdict import CategoryScore, Scorecard, Verdict
from app.services.arena import BYOM_ARENA_ID
from app.services.matchmaking import CLOUD_QUEUE_ID, Matchmaker
from app.services.rewards import MatchReport, record_match
from test_byom_queue import connect, paired_device


def _sample_verdict() -> Verdict:
    return Verdict(
        scorecard=Scorecard(
            argument_quality=CategoryScore(pro=4, con=3),
            support_for_claims=CategoryScore(pro=4, con=3),
            weighing_and_persuasiveness=CategoryScore(pro=4, con=3),
            clarity_and_structure=CategoryScore(pro=4, con=3),
        ),
        winner="pro",
        reason="Better imagery.",
    )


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
    assert response.json()["queue"]["game"] == "Poem"
    entry = app.state.matchmaker.queued_users[user.id]
    assert entry.key == (CLOUD_QUEUE_ID, None, "Poem")
    assert entry.game == "Poem"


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
        assert mm.get_status(debate_p)["status"] == "queued"

        mm.register(poem_p2, model_id, 1000, game="Poem")
        await mm.match_available_players()
        assert engine.call_count == 1

    # Cancel Quick Queue entry before pairing.
    story_quick = uuid4()
    mm.register(story_quick, None, 1000, game="Short Story")
    mm.cancel(story_quick)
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
    assert mm.get_status(u1.id)["status"] == "queued"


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

        def __init__(self, model=None, **_kwargs):
            self.client = SimpleNamespace(close=AsyncMock())

        async def stream(self, messages, max_tokens=80, phase="opening"):
            PoemClient.calls.append((phase, messages))
            yield "Storm clouds gather."

    match_id = uuid4()
    engine = GameEngine(match_id, (p1.id, p2.id), model.id, game_type=PoemGame())
    engine.MATCH_INTRO_SECONDS = 0
    engine.PAUSE_SECONDS = 0
    engine.SPEAKER_GAP_SECONDS = 0
    engine.TYPE_CHARS_PER_SECOND = 10_000
    for pid in (p1.id, p2.id):
        engine.connections[pid] = SimpleNamespace(send_json=AsyncMock())
        engine.joined.add(pid)
        engine.prompts[pid] = "Use vivid imagery."
        engine.prompt_received[pid].set()
    engine.both_joined.set()
    engine.judge_clients = SimpleNamespace(
        judge=AsyncMock(return_value=_sample_verdict()),
        client=SimpleNamespace(close=AsyncMock()),
    )

    @asynccontextmanager
    async def session_ctx():
        yield db_session

    with (
        patch("app.engine.game_engine.SessionFactory", session_ctx),
        patch("app.engine.game_engine.OpenAIModelClient", PoemClient),
    ):
        await engine.run()

    # Two rounds (opening + rebuttal) x 2 players = 4 turns.
    assert len(PoemClient.calls) == 4
    sent_types = [call.args[0]["type"] for call in engine.connections[p1.id].send_json.call_args_list]
    assert "SIDE_SELECTION_OPEN" not in sent_types
    match_state = next(call.args[0] for call in engine.connections[p1.id].send_json.call_args_list if call.args[0]["type"] == "MATCH_STATE")
    assert match_state["payload"]["game"] == "Poem"
    assert match_state["payload"]["topic"]["game"] == "Poem"

    await db_session.commit()
    await record_match(db_session, MatchReport(
        match_id=match_id, model_id=model.id, topic_id=poem_topic.id, challenge_day=None,
        sides=dict(engine.sides), result=engine.result, ended_at=datetime.now(UTC),
        model_names=dict(engine.model_names), rating_ladder_slug="cloud-arena", game="Poem",
    ))
    log_in(p1)
    [summary] = (await client.get(f"/v1/users/{p1.id}/matches")).json()["items"]
    assert summary["game"] == "Poem"
    detail = (await client.get(f"/v1/matches/{match_id}")).json()
    assert detail["game"] == "Poem"


async def test_custom_lobby_supports_multiple_games_and_topic_filtering(client, log_in, make_user, db_session):
    host = await make_user("lobby_host")
    debate_topic = Topic(category="Tech", game="Debate", topic="Should AI vote?", pro_position="Yes", con_position="No")
    poem_topic = Topic(category="Nature", game="Poem", topic="Moonlight on snow", pro_position="", con_position="")
    db_session.add_all([debate_topic, poem_topic])
    await db_session.commit()

    log_in(host)
    # GET /v1/topics?game=Poem returns only Poem topics.
    topics_resp = await client.get("/v1/topics", params={"game": "Poem"})
    assert topics_resp.status_code == 200
    items = topics_resp.json()["items"]
    assert [item["topic"] for item in items] == ["Moonlight on snow"]
    assert items[0]["game"] == "Poem"

    # Create a custom lobby (defaults to Debate), then switch to Poem.
    created = await client.post("/v1/lobbies")
    assert created.status_code == 201
    lobby = created.json()
    assert lobby["game"] == "Debate"
    lobby_id = lobby["id"]

    # Reject unknown game.
    bad_game = await client.patch(f"/v1/lobbies/{lobby_id}", json={"game": "Checkers"})
    assert bad_game.status_code == 422

    # Switch to Poem.
    switched = await client.patch(f"/v1/lobbies/{lobby_id}", json={"game": "Poem"})
    assert switched.status_code == 200
    assert switched.json()["game"] == "Poem"
    assert switched.json()["topic"]["kind"] == "random"

    # Reject listed topic from a different game.
    wrong_topic = await client.patch(f"/v1/lobbies/{lobby_id}", json={"topic": {"kind": "listed", "topic_id": str(debate_topic.id)}})
    assert wrong_topic.status_code == 422

    # Accept listed Poem topic.
    ok_listed = await client.patch(f"/v1/lobbies/{lobby_id}", json={"topic": {"kind": "listed", "topic_id": str(poem_topic.id)}})
    assert ok_listed.status_code == 200
    assert ok_listed.json()["topic"]["topic"]["topic"] == "Moonlight on snow"

    # Accept custom Poem topic with blank positions.
    ok_custom = await client.patch(f"/v1/lobbies/{lobby_id}", json={"topic": {"kind": "custom", "topic": "Autumn wind"}})
    assert ok_custom.status_code == 200
    custom_topic = ok_custom.json()["topic"]["topic"]
    assert custom_topic["topic"] == "Autumn wind"
    assert ok_custom.json()["game"] == "Poem"
    assert custom_topic["pro_position"] == ""
    assert custom_topic["con_position"] == ""

    # Changing game back to Debate without supplying a topic resets topic to random.
    back = await client.patch(f"/v1/lobbies/{lobby_id}", json={"game": "Debate"})
    assert back.status_code == 200
    assert back.json()["game"] == "Debate"
    assert back.json()["topic"]["kind"] == "random"
