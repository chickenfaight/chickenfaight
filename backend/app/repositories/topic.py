import secrets
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.game_types import DEFAULT_GAME
from app.models.topic import Topic


class TopicRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, topic_id: UUID) -> Topic | None:
        return await self.session.get(Topic, topic_id)

    async def get_random_active(self, game: str = DEFAULT_GAME) -> Topic | None:
        """Any active topic of `game` with equal chance, drawn from the OS's random source rather
        than Postgres's per-connection `random()`."""
        ids = list(await self.session.scalars(
            select(Topic.id).where(Topic.is_active.is_(True), Topic.game == game)))
        return await self.session.get(Topic, secrets.choice(ids)) if ids else None

    async def sample_active(self, query: str | None, limit: int, game: str | None = None) -> list[Topic]:
        """Up to `limit` different active topics matching `query` (and `game`, if given), chosen at
        random and in random order, so each look at the list shows a fresh mix."""
        ids = list(await self.session.scalars(self._active(query, select(Topic.id), game)))
        picked = secrets.SystemRandom().sample(ids, min(limit, len(ids)))
        found = {topic.id: topic for topic in await self.session.scalars(select(Topic).where(Topic.id.in_(picked)))}
        return [found[topic_id] for topic_id in picked if topic_id in found]

    async def get_by_content(
        self, topic: str, pro_position: str, con_position: str, category: str, game: str = DEFAULT_GAME
    ) -> Topic | None:
        statement = select(Topic).where(
            Topic.category == category,
            Topic.game == game,
            Topic.topic == topic,
            Topic.pro_position == pro_position,
            Topic.con_position == con_position,
            Topic.is_custom.is_(False),
        ).limit(1)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def count(self) -> int:
        return await self.session.scalar(
            select(func.count()).select_from(Topic).where(Topic.is_custom.is_(False))) or 0

    async def list_recent(self, limit: int) -> list[Topic]:
        """Newest first, ties broken by ID so the order is stable."""
        statement = (select(Topic).where(Topic.is_custom.is_(False))
                     .order_by(Topic.created_at.desc(), Topic.id.desc()).limit(limit))
        return list(await self.session.scalars(statement))

    async def search_active(self, query: str | None, limit: int, offset: int, game: str | None = None) -> list[Topic]:
        """Active topics by category then topic, matching `query` in either, ignoring case."""
        statement = self._active(query, select(Topic), game)
        statement = statement.order_by(Topic.category, Topic.topic, Topic.id).limit(limit).offset(offset)
        return list(await self.session.scalars(statement))

    @staticmethod
    def _active(query: str | None, statement, game: str | None = None):
        """`statement` limited to active topics of `game` (any, if None) matching `query` in the
        topic or category, ignoring case."""
        statement = statement.where(Topic.is_active.is_(True))
        if game:
            statement = statement.where(Topic.game == game)
        if query:
            pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            statement = statement.where(
                Topic.topic.ilike(pattern, escape="\\") | Topic.category.ilike(pattern, escape="\\"))
        return statement

    def add(self, topic: Topic) -> None:
        self.session.add(topic)
