"""A player's own notifications: listing, the unread count, and marking them read."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification
from app.schemas.schemas import NotificationRead, NotificationsPage


class NotificationService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list(self, user_id: UUID, limit: int, offset: int) -> NotificationsPage:
        rows = list(await self.session.scalars(
            select(Notification).where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit + 1).offset(offset)
        ))
        items = [NotificationRead(
            id=row.id, kind=row.kind, match_id=row.match_id, outcome=row.outcome, topic=row.topic,
            read=row.read_at is not None, created_at=row.created_at,
        ) for row in rows[:limit]]
        return NotificationsPage(items=items, next_offset=offset + limit if len(rows) > limit else None)

    async def unread_count(self, user_id: UUID) -> int:
        return await self.session.scalar(
            select(func.count()).select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        ) or 0

    async def mark_read(self, user_id: UUID, ids: list[UUID] | None) -> None:
        """Mark the user's listed notifications (all, without `ids`) read; anyone else's IDs do nothing."""
        statement = (update(Notification)
                     .where(Notification.user_id == user_id, Notification.read_at.is_(None))
                     .values(read_at=datetime.now(UTC)))
        if ids is not None:
            statement = statement.where(Notification.id.in_(ids))
        # A read may already have begun the request's transaction, so finish it with commit().
        await self.session.execute(statement)
        await self.session.commit()
