from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit
from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.schemas.schemas import EndpointCheck, EndpointCreate, EndpointRead, EndpointUpdate
from app.services.endpoints import EndpointService

# Players' own OpenAI-compatible endpoints (BYOK); each player sees and changes only their own.
router = APIRouter(prefix="/endpoints", tags=["endpoints"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]
# Saving and checking reach out to player-chosen servers, so both are limited per player.
change_limit = rate_limit(burst=10, per_minute=20)


@router.get("", response_model=list[EndpointRead])
async def list_endpoints(user: CurrentUserDependency, session: SessionDependency) -> list[EndpointRead]:
    return [EndpointRead.of(endpoint) for endpoint in await EndpointService(session).list(user)]


@router.post("", response_model=EndpointRead, status_code=status.HTTP_201_CREATED, dependencies=[change_limit])
async def create_endpoint(body: EndpointCreate, user: CurrentUserDependency, session: SessionDependency) -> EndpointRead:
    return EndpointRead.of(await EndpointService(session).create(user, body))


@router.patch("/{endpoint_id}", response_model=EndpointRead, dependencies=[change_limit])
async def update_endpoint(endpoint_id: UUID, body: EndpointUpdate, user: CurrentUserDependency, session: SessionDependency) -> EndpointRead:
    return EndpointRead.of(await EndpointService(session).update(user, endpoint_id, body))


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(endpoint_id: UUID, user: CurrentUserDependency, session: SessionDependency) -> Response:
    await EndpointService(session).delete(user, endpoint_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{endpoint_id}/test", response_model=EndpointCheck, dependencies=[rate_limit(burst=5, per_minute=10)])
async def test_endpoint(endpoint_id: UUID, user: CurrentUserDependency, session: SessionDependency) -> EndpointCheck:
    result = await EndpointService(session).check(user, endpoint_id)
    return EndpointCheck(ok=result.ok, code=result.code, detail=result.detail, latency_ms=result.latency_ms)
