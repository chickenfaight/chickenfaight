from fastapi import APIRouter

from app.auth.dependencies import CurrentUserDependency
from app.engine.game_types import list_game_types
from app.schemas import GameOption

router = APIRouter(prefix="/games", tags=["games"])


@router.get("", response_model=list[GameOption])
async def list_games(user: CurrentUserDependency) -> list[GameOption]:
    """List supported game options."""
    return [
        GameOption(
            id=game.name,
            name=game.name,
            description=game.description,
            side_names=game.side_names,
            has_positions=game.has_positions,
            topic_label=game.topic_label,
            output_label=game.output_label,
        )
        for game in list_game_types()
    ]
