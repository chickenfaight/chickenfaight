from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit
from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.schemas import Friend, FriendList, FriendshipStatus, FriendsPage
from app.services.friend import FriendService

router = APIRouter(prefix="/friends", tags=["friends"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]

# Every change to friends or requests shares one budget.
write_limit = rate_limit(burst=10, per_minute=20)


def friendship_changed(request: Request, first: UUID, second: UUID, *, friends: bool) -> None:
    """Keep in-memory presence and custom lobby invitations in sync with friendships."""
    if (hub := getattr(request.app.state, "social", None)) is not None:
        hub.friendship_changed(first, second, friends=friends)
    if not friends and (lobbies := getattr(request.app.state, "lobbies", None)) is not None:
        lobbies.revoke_invites_between(first, second)


@router.get("", response_model=FriendList, dependencies=[rate_limit(burst=20, per_minute=60)])
async def list_friends(
    request: Request,
    user: CurrentUserDependency,
    session: SessionDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FriendList:
    page = await FriendService(session).list_friends(user, limit, offset)
    hub = getattr(request.app.state, "social", None)
    return FriendList(
        items=[Friend(**friend.model_dump(), online=hub is not None and hub.is_online(friend.id))
               for friend in page.items],
        next_offset=page.next_offset,
    )


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[write_limit])
async def remove_friend(user_id: UUID, request: Request, user: CurrentUserDependency, session: SessionDependency) -> None:
    await FriendService(session).remove_friend(user, user_id)
    friendship_changed(request, user.id, user_id, friends=False)


@router.get("/requests", response_model=FriendsPage, dependencies=[rate_limit(burst=20, per_minute=60)])
async def list_requests(
    user: CurrentUserDependency,
    session: SessionDependency,
    direction: Literal["incoming", "outgoing"] = "incoming",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FriendsPage:
    return await FriendService(session).list_requests(user, direction, limit, offset)


@router.put("/requests/{user_id}", response_model=FriendshipStatus, dependencies=[write_limit])
async def send_request(user_id: UUID, request: Request, user: CurrentUserDependency, session: SessionDependency) -> FriendshipStatus:
    result = await FriendService(session).send_request(user, user_id)
    if result.is_friend:  # they had already asked, so this accepted
        friendship_changed(request, user.id, user_id, friends=True)
    return result


@router.post("/requests/{user_id}/accept", status_code=status.HTTP_204_NO_CONTENT, dependencies=[write_limit])
async def accept_request(user_id: UUID, request: Request, user: CurrentUserDependency, session: SessionDependency) -> None:
    await FriendService(session).accept_request(user, user_id)
    friendship_changed(request, user.id, user_id, friends=True)


@router.delete("/requests/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[write_limit])
async def remove_request(user_id: UUID, user: CurrentUserDependency, session: SessionDependency) -> None:
    await FriendService(session).remove_request(user, user_id)
