import logging
import random
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit
from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.models.user import User
from app.models.ladder_rating import BYOM_LADDER_SLUG, CLOUD_LADDER_SLUG, DEFAULT_ELO, Ladder
from sqlalchemy import select
from app.repositories.arena import ArenaRepository
from app.schemas.schemas import OwnAsyncChallenge, QueueRequest, QueueStatus
from app.services.async_challenges import AsyncChallengeService
from app.services.arena import BYOM_ARENA_ID, ArenaService
from app.services.bilc import BilcService
from app.services.endpoints import EndpointService
from app.services.bilc_connections import BilcConnections
from app.services.matchmaking import Matchmaker
from app.services.challenge import today
from app.services.exceptions import (
    ArenaNotFoundError,
    AsyncAlreadyPendingError,
    AsyncNotAvailableError,
    BilcBusyError,
    BilcModelOfflineError,
    BilcOfflineError,
    ChallengeAlreadyCompletedError,
    InLobbyError,
    QueueInvalidError,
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
) -> QueueStatus:
    """Registers user to the matchmaking queue."""
    require_tag(user)
    try:
        game = get_game_type(body.game).name
    except ValueError as exc:
        raise QueueInvalidError(str(exc)) from exc
    if body.daily and game != DEFAULT_GAME:
        raise QueueInvalidError("The daily challenge is only available for Debate.")

    matchmaker: Matchmaker = request.app.state.matchmaker
    if (lobbies := getattr(request.app.state, "lobbies", None)) is not None and lobbies.lobby_of(user.id):
        raise InLobbyError("Leave your custom lobby to queue for ranked play.")
    if body.model_id == BYOM_ARENA_ID:
        await queue_byom(body, request, user, session, game=game)
        return matchmaker.get_status(user.id)
    if body.bilc_id is not None or body.bilc_model_id is not None or body.endpoint_id is not None:
        raise QueueInvalidError("Only the BYOM arena takes a device or endpoint.")
    if body.daily and body.model_id is None:
        raise QueueInvalidError("Choose a provided model for the daily challenge.")
    model_name = None
    if body.model_id is not None:
        model_name = (await ArenaService(session).get_active(body.model_id)).display_name
    challenge_day = None
    if body.daily:
        challenge_day = today()
        if await completed_challenge(session, user.id, challenge_day):
            raise ChallengeAlreadyCompletedError()
    rating = None
    if body.model_id is not None:
        rating_service = RatingService(session)
        # Every cloud model shares one ladder (US9).
        res = await session.execute(select(Ladder).where(Ladder.slug == CLOUD_LADDER_SLUG))
        ladder = res.scalars().one_or_none()
        if ladder is None:
            # The model is fine, so without this the 404 would give no clue; it's a setup problem.
            logger.warning("The cloud ladder is missing, so no model can be queued for. Run `uv run python -m app.db.seed_ladders`.")
            raise ArenaNotFoundError()
        rating = await rating_service.get_rating(user.id, ladder.id)
    elo = rating.elo if rating is not None else DEFAULT_ELO
    matchmaker.register(user.id, body.model_id, elo, challenge_day, model_display_name=model_name, game=game)

    return matchmaker.get_status(user.id)


async def byom_elo(session: AsyncSession, user: User) -> int:
    """The caller's Elo on the BYOM ladder, which is all BYOM pairing looks at."""
    ladder = (await session.execute(select(Ladder).where(Ladder.slug == BYOM_LADDER_SLUG))).scalars().one_or_none()
    rating = await RatingService(session).get_rating(user.id, ladder.id) if ladder is not None else None
    return rating.elo if rating is not None else DEFAULT_ELO


async def queue_byom(body: QueueRequest, request: Request, user: User, session: AsyncSession, *, game: str = DEFAULT_GAME) -> None:
    """The BYOM arena needs one of the caller's own devices, connected and not already playing, or one
    of their saved endpoints."""
    if body.daily:
        raise QueueInvalidError("The daily challenge isn't played in the BYOM arena.")
    if [body.bilc_id, body.bilc_model_id, body.endpoint_id].count(None) != 2:
        raise QueueInvalidError("Choose one of your BILC devices or saved endpoints to play with.")
    if body.endpoint_id is not None:
        endpoint = await EndpointService(session).get_owned(user, body.endpoint_id)
        request.app.state.matchmaker.register_byom(user.id, None, await byom_elo(session, user), endpoint_id=endpoint.id, game=game)
        return
    service = BilcService(session)
    local_name = None
    if body.bilc_model_id is not None:
        device, model = await service.get_owned_model(user, body.bilc_model_id)
        local_name = model.local_name
    else:
        device = await service.get_owned(user, body.bilc_id)
    bilc: BilcConnections = request.app.state.bilc_connections
    match bilc.status(device.id):
        case "offline":
            raise BilcOfflineError()
        case "busy":
            raise BilcBusyError()
    if bilc.hello(device.id) is None:  # disconnected since the status check
        raise BilcOfflineError()
    played = bilc.offered_model(device.id, local_name)
    if played is None:
        raise BilcModelOfflineError()
    elo = await byom_elo(session, user)
    if bilc.hello(device.id) is None:  # disconnected while the rating loaded
        raise BilcOfflineError()
    request.app.state.matchmaker.register_byom(user.id, device.id, elo, device_model=played.name, game=game)

@router.delete("/queue", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_queue(request: Request, user: CurrentUserDependency) -> Response:
    """Removes user from the queue."""
    request.app.state.matchmaker.cancel(user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("/status", status_code=status.HTTP_200_OK)
async def queue_status(request: Request, user: CurrentUserDependency) -> QueueStatus:
    """Gets user queued status."""
    return request.app.state.matchmaker.get_status(user.id)


# Asynchronous challenges (PROTOCOL.md, "Asynchronous challenges"). One bucket for posting and withdrawing.
async_writes = rate_limit(burst=5, per_minute=10)


@router.post("/async", status_code=status.HTTP_202_ACCEPTED, dependencies=[async_writes])
async def post_async_challenge(request: Request, user: CurrentUserDependency, session: SessionDependency) -> QueueStatus:
    """Leave the queue for a one-player match that posts a challenge."""
    require_tag(user)
    matchmaker: Matchmaker = request.app.state.matchmaker
    model_id = matchmaker.async_model(user.id)
    if await AsyncChallengeService(session).get_own(user.id) is not None:
        raise AsyncAlreadyPendingError()
    if model_id is None:  # Quick Queue: a random playable cloud model, as a Quick Queue pair would get
        model_ids = await ArenaRepository(session).get_queueable_model_ids()
        if not model_ids:
            raise AsyncNotAvailableError()
        model_id = random.choice(model_ids)
    matchmaker.start_async_host(user.id, model_id)
    return matchmaker.get_status(user.id)


@router.get("/async")
async def get_async_challenge(user: CurrentUserDependency, session: SessionDependency) -> OwnAsyncChallenge:
    return OwnAsyncChallenge(challenge=await AsyncChallengeService(session).read_own(user.id))


@router.delete("/async", status_code=status.HTTP_204_NO_CONTENT, dependencies=[async_writes])
async def withdraw_async_challenge(user: CurrentUserDependency, session: SessionDependency) -> Response:
    await AsyncChallengeService(session).withdraw(user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
