from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit
from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.schemas.schemas import MarkNotificationsRead, NotificationsPage, UnreadCount
from app.services.notifications import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("", dependencies=[rate_limit(burst=20, per_minute=60)])
async def list_notifications(
    user: CurrentUserDependency,
    session: SessionDependency,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationsPage:
    return await NotificationService(session).list(user.id, limit, offset)


@router.get("/unread-count", dependencies=[rate_limit(burst=10, per_minute=30)])
async def unread_count(user: CurrentUserDependency, session: SessionDependency) -> UnreadCount:
    return UnreadCount(count=await NotificationService(session).unread_count(user.id))


@router.post("/read", status_code=status.HTTP_204_NO_CONTENT, dependencies=[rate_limit(burst=20, per_minute=60)])
async def mark_read(body: MarkNotificationsRead, user: CurrentUserDependency, session: SessionDependency) -> Response:
    await NotificationService(session).mark_read(user.id, body.ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
