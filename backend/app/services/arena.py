from functools import cache
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed_models import read_arena_model_order
from app.models import Model
from app.repositories.arena import ArenaRepository
from app.schemas.schemas import ArenaRead
from app.services.exceptions import ArenaNotFoundError

# The BYOM arena isn't a `models` row: each player brings their own model through BILC. Its ID is
# fixed so clients can queue for it like any arena (PROTOCOL.md, "BYOM arena").
BYOM_ARENA_ID = UUID("6f1c9a52-3d8e-4b7a-9e21-b10c0000b10c")
BYOM_ARENA = ArenaRead(id=BYOM_ARENA_ID, display_name="Bring your own model", kind="byom")


@cache
def _listed_position() -> dict[str, int]:
    return {model_id: index for index, model_id in enumerate(read_arena_model_order())}


def _arena_order(model: Model) -> tuple[int, str]:
    # arena_models.txt order, so its first model is every client's default; unlisted models last.
    return _listed_position().get(model.api_model_id, len(_listed_position())), model.display_name


class ArenaService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.arenas = ArenaRepository(session)

    async def list_active(self) -> list[ArenaRead]:
        arenas = sorted(await self.arenas.get_active_arenas(), key=lambda arena: _arena_order(arena[0]))
        return [ArenaRead(
            id=model.id, display_name=model.display_name,
            provider_slug=provider_slug, model_slug=model.api_model_id,
        ) for model, provider_slug in arenas] + [BYOM_ARENA]

    async def get_active(self, model_id: UUID) -> Model:
        model = await self.arenas.get_active_arena(model_id)
        if model is None:
            raise ArenaNotFoundError()
        return model
