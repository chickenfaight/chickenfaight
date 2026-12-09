from collections.abc import Sequence

from sqlalchemy import Row, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ladder, Rating, User
from app.models.ladder_rating import BYOM_LADDER_SLUG, CLOUD_LADDER_SLUG
from app.services.leagues import PLACEMENT_MATCHES


class LadderRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _active():
        # The two ladders (US9); any other row is left over and never shown.
        return (
            select(Ladder, Ladder.display_name)
            .where(Ladder.is_active.is_(True), Ladder.slug.in_((CLOUD_LADDER_SLUG, BYOM_LADDER_SLUG)))
        )

    async def list_active(self) -> Sequence[Row[tuple[Ladder, str]]]:
        statement = self._active().order_by(case((Ladder.kind == "byom", 1), else_=0), Ladder.slug)
        return (await self.session.execute(statement)).all()

    async def get_active(self, slug: str) -> Ladder | None:
        return await self.session.scalar(self._active().where(Ladder.slug == slug))

    async def get_by_slug(self, slug: str) -> Ladder | None:
        return await self.session.scalar(select(Ladder).where(Ladder.slug == slug))

    async def ranked_players(self, ladder: Ladder, limit: int, offset: int) -> Sequence[Row[tuple[User, Rating]]]:
        statement = (
            select(User, Rating)
            .join(Rating, Rating.user_id == User.id)
            # Players still in placement have no league yet, so they aren't ranked.
            .where(Rating.ladder_id == ladder.id, Rating.games_played >= PLACEMENT_MATCHES, User.tag.is_not(None))
            .order_by(Rating.elo.desc(), func.lower(User.tag))
            .limit(limit)
            .offset(offset)
        )
        return (await self.session.execute(statement)).all()
