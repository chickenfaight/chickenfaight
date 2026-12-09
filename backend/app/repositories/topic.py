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
        statement = (
            select(Topic)
            .where(Topic.is_active.is_(True), Topic.game == game)
            .order_by(func.random())
            .limit(1)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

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
        statement = select(Topic).where(Topic.is_active.is_(True))
        if game:
            statement = statement.where(Topic.game == game)
        if query:
            pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            statement = statement.where(
                Topic.topic.ilike(pattern, escape="\\") | Topic.category.ilike(pattern, escape="\\"))
        statement = statement.order_by(Topic.category, Topic.topic, Topic.id).limit(limit).offset(offset)
        return list(await self.session.scalars(statement))

    def add(self, topic: Topic) -> None:
        self.session.add(topic)
