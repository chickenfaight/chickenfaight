import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.models.user import User
from app.models.ladder_rating import DEFAULT_ELO, Ladder
from sqlalchemy import select
from app.schemas.schemas import QueueRequest
from app.services.arena import BYOM_ARENA_ID, ArenaService
from app.services.bilc import BilcService
from app.services.bilc_connections import BilcConnections
from app.services.matchmaking import Matchmaker
from app.services.challenge import today
from app.services.exceptions import (
    ArenaNotFoundError,
    BilcBusyError,
    BilcOfflineError,
    ByomQueueInvalidError,
    ChallengeAlreadyCompletedError,
)
from app.services.rewards import completed_challenge
from app.services.user import require_tag
from app.services.rating import RatingService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/match", tags=["match"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("/queue", status_code=status.HTTP_202_ACCEPTED)
async def queue_match(
    body: QueueRequest,
    request: Request,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> dict[str, str]:
    """Registers user to the matchmaking queue."""
    require_tag(user)
    try:
        game = get_game_type(body.game).name
    except ValueError as exc:
        raise ByomQueueInvalidError(str(exc)) from exc
    if body.daily and game != DEFAULT_GAME:
        raise ByomQueueInvalidError("The daily challenge is only available for Debate.")

    matchmaker: Matchmaker = request.app.state.matchmaker
    if body.model_id == BYOM_ARENA_ID:
        await queue_byom(body, request, user, session, game=game)
        return matchmaker.get_status(user.id)
    if body.bilc_id is not None:
        raise ByomQueueInvalidError("Only the BYOM arena takes a device.")
    if body.model_id is not None:
        await ArenaService(session).require_active(body.model_id)
    challenge_day = None
    if body.daily:
        challenge_day = today()
        if await completed_challenge(session, user.id, challenge_day):
            raise ChallengeAlreadyCompletedError()
    rating = None
    if body.model_id is not None:
        rating_service = RatingService(session)
        res = await session.execute(select(Ladder).where(Ladder.slug == f"ladder-{body.model_id}"))
        ladder = res.scalars().one_or_none()
        if ladder is None:
            # The model is fine, so without this the 404 would give no clue; it's a setup problem.
            logger.warning("Model %s has no ladder, so it can't be queued for. Run `uv run python -m app.db.seed_ladders`.", body.model_id)
            raise ArenaNotFoundError()
        rating = await rating_service.get_rating(user.id, ladder.id)
    elo = rating.elo if rating is not None else DEFAULT_ELO
    matchmaker.register(user.id, body.model_id, elo, challenge_day, game=game)

    return matchmaker.get_status(user.id)


async def queue_byom(body: QueueRequest, request: Request, user: User, session: AsyncSession, *, game: str = DEFAULT_GAME) -> None:
    """The BYOM arena needs one of the caller's own devices, connected and not already playing."""
    if body.daily:
        raise ByomQueueInvalidError("The daily challenge isn't played in the BYOM arena.")
    if body.bilc_id is None:
        raise ByomQueueInvalidError("Choose one of your BILC devices to play with.")
    device = await BilcService(session).get_owned(user, body.bilc_id)
    bilc: BilcConnections = request.app.state.bilc_connections
    match bilc.status(device.id):
        case "offline":
            raise BilcOfflineError()
        case "busy":
            raise BilcBusyError()
    size_class = bilc.size_class(device.id)
    if size_class is None:  # disconnected since the status check
        raise BilcOfflineError()
    request.app.state.matchmaker.register_byom(user.id, device.id, size_class, game=game)

@router.delete("/queue", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_queue(request: Request, user: CurrentUserDependency) -> Response:
    """Removes user from the queue."""
    request.app.state.matchmaker.cancel(user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("/status", status_code=status.HTTP_200_OK)
async def queue_status(request: Request, user: CurrentUserDependency):
    """Gets user queued status."""
    return request.app.state.matchmaker.get_status(user.id)
