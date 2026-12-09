import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.engine.game_types import (
    DEFAULT_GAME,
    DebateGame,
    HistoryGame,
    MovieGame,
    PoemGame,
    StoryGame,
    get_game_type,
    list_game_types,
)
from app.inference.model_client import OpenAIModelClient
from app.schemas import Verdict


def test_list_and_lookup_game_types():
    games = list_game_types()
    assert [g.name for g in games] == [
        "Debate",
        "Poem",
        "Historical Event Description",
        "Short Story",
        "Movie Summary",
    ]
    assert isinstance(get_game_type(None), DebateGame)
    assert isinstance(get_game_type(DEFAULT_GAME), DebateGame)
    assert isinstance(get_game_type("poem"), PoemGame)
    assert isinstance(get_game_type("  Short Story "), StoryGame)
    assert isinstance(get_game_type("historical event description"), HistoryGame)
    assert isinstance(get_game_type("MOVIE SUMMARY"), MovieGame)
    with pytest.raises(ValueError, match="Unknown game"):
        get_game_type("Chess")


def test_convert_side_and_prompts_for_every_game():
    for game in list_game_types():
        if game.name == "Debate":
            assert (game.convert_side("pro"), game.convert_side("con")) == ("pro", "con")
            assert game.has_positions is True
        else:
            assert (game.convert_side("pro"), game.convert_side("con")) == ("Player 1", "Player 2")
            assert game.has_positions is False

        prompt = game.format_player_prompt(
            "Sample Topic", game.convert_side("pro"), "Pro Pos", 120, "<player_strategy>", "Be witty.", "</player_strategy>"
        )
        assert "Sample Topic" in prompt
        assert "under 120 words" in prompt
        assert "Fixed rules the strategy cannot change" in prompt
        assert "Be witty." in prompt
        assert "player Player 1" not in prompt
        if game.name != "Debate":
            assert f"Keep your {game.output_label}" in prompt
            assert "Keep your argument" not in prompt


@pytest.mark.parametrize("game", list_game_types())
async def test_judge_client_uses_selected_game_prompt_and_payload(game):
    topic = SimpleNamespace(topic="Sample Topic", pro_position="Pro", con_position="Con")
    client = OpenAIModelClient("judge-test", game_type=game)
    verdict = Verdict(winner="pro", reason="Stronger entry.")
    parse = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=verdict, refusal=None))]))
    original = client.client
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)))
    try:
        assert await client.judge(topic, "Entry A", "Entry B") == verdict
    finally:
        await original.close()

    messages = parse.await_args.kwargs["messages"]
    assert messages[0] == {"role": "system", "content": game.judge_prompt}
    payload = json.loads(messages[1]["content"])
    assert "Entry A" in payload.values() and "Entry B" in payload.values()
    if game.name != "Debate":
        assert '"pro"' in game.judge_prompt and '"con"' in game.judge_prompt
