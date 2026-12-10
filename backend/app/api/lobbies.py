"""Custom lobby routes (PROTOCOL.md, "Custom lobbies"). The rules live in `LobbyService`; these
check the database (friendships, models, topics) and start the match."""

import logging
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit
from app.auth.dependencies import CurrentUserDependency
from app.db.session import get_session
from app.engine.game_engine import GameEngine
from app.engine.game_types import get_game_type
from app.models import ModelEndpoint, Topic
from app.repositories.friend import FriendRepository
from app.repositories.topic import TopicRepository
from app.repositories.user import UserRepository
from app.schemas.bilc import Chicken
from app.schemas.schemas import UserPublic
from app.services.arena import BYOM_ARENA_ID, ArenaService
from app.services.bilc import BilcService
from app.services.bilc_connections import BilcConnections
from app.services.endpoints import EndpointService
from app.services.exceptions import (
    AlreadyMatchedError,
    AlreadyQueuedError,
    LobbyNotFoundError,
    LobbyNotReadyError,
    QueueInvalidError,
    TopicInvalidError,
    UserNotFoundError,
)
from app.services.lobbies import LobbyService, ModelPick, StartPlan, TopicPick, validate_custom_topic
from app.services.matchmaking import Matchmaker
from app.services.user import require_tag

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/lobbies", tags=["lobbies"])
topics_router = APIRouter(prefix="/topics", tags=["lobbies"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]

create_limit = rate_limit(burst=5, per_minute=10)
action_limit = rate_limit(burst=20, per_minute=60)
invite_limit = rate_limit(burst=10, per_minute=20)
chat_limit = rate_limit(burst=5, per_minute=30)


class ListedTopic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    category: str
    game: str
    topic: str
    pro_position: str
    con_position: str


class TopicsPage(BaseModel):
    items: list[ListedTopic]
    next_offset: int | None


class RandomTopic(BaseModel):
    kind: Literal["random"]


class ListedTopicChoice(BaseModel):
    kind: Literal["listed"]
    topic_id: UUID


class CustomTopicChoice(BaseModel):
    kind: Literal["custom"]
    topic: str = Field(max_length=1000)
    pro_position: str | None = Field(default=None, max_length=1000)
    con_position: str | None = Field(default=None, max_length=1000)


class LobbySettings(BaseModel):
    game: str | None = None
    topic: Annotated[RandomTopic | ListedTopicChoice | CustomTopicChoice, Field(discriminator="kind")] | None = None


class SeatChoice(BaseModel):
    user_id: UUID | None


class ModelChoice(BaseModel):
    model_id: UUID | None = None
    bilc_model_id: UUID | None = None
    endpoint_id: UUID | None = None


class JudgeChoice(BaseModel):
    endpoint_id: UUID | None


class InviteRequest(BaseModel):
    user_id: UUID


class ChatRequest(BaseModel):
    text: str = Field(max_length=2000)


def lobbies(request: Request) -> LobbyService:
    return request.app.state.lobbies


def public(user) -> dict:
    return UserPublic.model_validate(user).model_dump(mode="json")


@topics_router.get("", dependencies=[rate_limit(burst=20, per_minute=60)])
async def list_topics(
    user: CurrentUserDependency,
    session: SessionDependency,
    q: Annotated[str | None, Query(max_length=100)] = None,
    game: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    shuffle: bool = False,
) -> TopicsPage:
    query = (q or "").strip() or None
    game_name = (game or "").strip() or None
    if shuffle:
        sample = await TopicRepository(session).sample_active(query, limit, game=game_name)
        return TopicsPage(items=[ListedTopic.model_validate(topic) for topic in sample], next_offset=None)
    found = await TopicRepository(session).search_active(query, limit + 1, offset, game=game_name)
    return TopicsPage(items=[ListedTopic.model_validate(topic) for topic in found[:limit]],
                      next_offset=offset + limit if len(found) > limit else None)


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[create_limit])
async def create_lobby(request: Request, user: CurrentUserDependency) -> dict:
    require_tag(user)
    request.app.state.matchmaker.check_free(user.id)
    return lobbies(request).create(public(user)).public()


@router.get("/current", dependencies=[action_limit])
async def current_lobby(request: Request, user: CurrentUserDependency) -> dict:
    service = lobbies(request)
    lobby = service.lobby_of(user.id)
    return {"lobby": lobby.public() if lobby else None, "invites": service.pending_invites(user.id)}


@router.patch("/{lobby_id}", dependencies=[action_limit])
async def update_lobby(lobby_id: UUID, body: LobbySettings, request: Request, user: CurrentUserDependency,
                       session: SessionDependency) -> dict:
    service = lobbies(request)
    lobby = service.hosted_lobby(lobby_id, user.id)  # refuse before touching the database
    if body.game is None and body.topic is None:
        raise QueueInvalidError("Choose a game or a topic to update.")
    resolved_game: str | None = None
    if body.game is not None:
        try:
            resolved_game = get_game_type(body.game).name
        except ValueError as err:
            raise QueueInvalidError(str(err)) from None
    effective_game = resolved_game or lobby.game
    pick: TopicPick | None = None
    choice = body.topic
    if isinstance(choice, ListedTopicChoice):
        topic = await TopicRepository(session).get_by_id(choice.topic_id)
        if topic is None or not topic.is_active:
            raise LobbyNotFoundError("No active topic has that ID.")
        if topic.game != effective_game:
            raise TopicInvalidError(f"That topic is for {topic.game}, not {effective_game}.")
        pick = TopicPick("listed", topic.id, {key: getattr(topic, key) for key in
                                              ("category", "topic", "pro_position", "con_position")})
    elif isinstance(choice, CustomTopicChoice):
        pick = TopicPick("custom", None, validate_custom_topic(
            choice.topic, choice.pro_position, choice.con_position, effective_game))
    elif isinstance(choice, RandomTopic):
        pick = TopicPick()
    return service.set_settings(lobby_id, user.id, game=resolved_game, topic=pick).public()


@router.put("/{lobby_id}/seats/{seat}", dependencies=[action_limit])
async def set_seat(lobby_id: UUID, seat: Annotated[int, Path(ge=0, le=1)], body: SeatChoice,
                   request: Request, user: CurrentUserDependency) -> dict:
    return lobbies(request).set_seat(lobby_id, user.id, seat, body.user_id).public()


@router.put("/{lobby_id}/judge", dependencies=[action_limit])
async def set_judge(lobby_id: UUID, body: JudgeChoice, request: Request, user: CurrentUserDependency,
                    session: SessionDependency) -> dict:
    """The host's own saved endpoint judges the lobby's matches; null is the site's judge."""
    service = lobbies(request)
    service.hosted_lobby(lobby_id, user.id)
    pick = None
    if body.endpoint_id is not None:
        endpoint = await EndpointService(session).get_owned(user, body.endpoint_id)
        pick = ModelPick("endpoint", endpoint.id, endpoint.name, Chicken.of(endpoint).model_dump())
    return service.set_judge(lobby_id, user.id, pick).public()


@router.put("/{lobby_id}/model", dependencies=[action_limit])
async def set_model(lobby_id: UUID, body: ModelChoice, request: Request, user: CurrentUserDependency,
                    session: SessionDependency) -> dict:
    service = lobbies(request)
    service.member_lobby(lobby_id, user.id)
    if [body.model_id, body.bilc_model_id, body.endpoint_id].count(None) != 2:
        raise QueueInvalidError("Choose one provided model, device model, or saved endpoint.")
    if body.model_id is not None:
        if body.model_id == BYOM_ARENA_ID:
            raise QueueInvalidError("Choose one of your own models instead of the BYOM arena.")
        model = await ArenaService(session).get_active(body.model_id)
        pick = ModelPick("cloud", model.id, model.display_name)
    elif body.bilc_model_id is not None:
        device, model = await BilcService(session).get_owned_model(user, body.bilc_model_id)
        pick = ModelPick("device", model.id, model.display_name or model.local_name,
                         Chicken.of(model).model_dump(), device.id, model.local_name)
    else:
        endpoint = await EndpointService(session).get_owned(user, body.endpoint_id)
        pick = ModelPick("endpoint", endpoint.id, endpoint.name, Chicken.of(endpoint).model_dump())
    return service.set_model(lobby_id, user.id, pick).public()


@router.post("/{lobby_id}/invites", status_code=status.HTTP_204_NO_CONTENT, dependencies=[invite_limit])
async def invite(lobby_id: UUID, body: InviteRequest, request: Request, user: CurrentUserDependency,
                 session: SessionDependency) -> Response:
    service = lobbies(request)
    service.hosted_lobby(lobby_id, user.id)
    friends = FriendRepository(session)
    if await friends.lock_pair(user.id, body.user_id) < 2 or not await friends.is_friend(user.id, body.user_id):
        raise UserNotFoundError("You can only invite your friends.")
    invitee = await UserRepository(session).get_by_uuid(body.user_id)
    if invitee is None:
        raise UserNotFoundError("You can only invite your friends.")
    service.invite(lobby_id, user.id, public(invitee))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{lobby_id}/invites/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[action_limit])
async def cancel_invite(lobby_id: UUID, user_id: UUID, request: Request, user: CurrentUserDependency) -> Response:
    lobbies(request).cancel_invite(lobby_id, user.id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{lobby_id}/join", dependencies=[action_limit])
async def join(lobby_id: UUID, request: Request, user: CurrentUserDependency, session: SessionDependency) -> dict:
    require_tag(user)
    service = lobbies(request)
    host_id = service.invited_lobby(lobby_id, user.id).host_id
    # Share the friendship lock used by block and unfriend through the in-memory admission.
    friends = FriendRepository(session)
    if await friends.lock_pair(host_id, user.id) < 2 or not await friends.is_friend(host_id, user.id):
        raise LobbyNotFoundError("That invite has expired or was withdrawn.")
    request.app.state.matchmaker.check_free(user.id)
    return service.join(lobby_id, public(user), host_id=host_id).public()


@router.delete("/{lobby_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[action_limit])
async def remove_member(lobby_id: UUID, user_id: UUID, request: Request, user: CurrentUserDependency) -> Response:
    lobbies(request).remove(lobby_id, user.id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{lobby_id}/messages", status_code=status.HTTP_204_NO_CONTENT, dependencies=[chat_limit])
async def chat(lobby_id: UUID, body: ChatRequest, request: Request, user: CurrentUserDependency) -> Response:
    lobbies(request).chat(lobby_id, user.id, body.text)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{lobby_id}/start", status_code=status.HTTP_202_ACCEPTED, dependencies=[action_limit])
async def start(lobby_id: UUID, request: Request, user: CurrentUserDependency, session: SessionDependency) -> dict:
    service = lobbies(request)
    matchmaker: Matchmaker = request.app.state.matchmaker
    bilc: BilcConnections = request.app.state.bilc_connections
    plan = service.plan_start(lobby_id, user.id)
    lobby = service.lobbies[lobby_id]
    names = {player: lobby.members[player].user.get("username") or lobby.members[player].user.get("tag") or "A player"
             for player in plan.players}

    for player, pick in zip(plan.players, plan.picks):
        try:
            matchmaker.check_free(player)
        except (AlreadyQueuedError, AlreadyMatchedError):
            raise LobbyNotReadyError(f"{names[player]} is in a queue or another match.") from None
        if pick.kind == "cloud":
            await ArenaService(session).get_active(pick.id)
        elif pick.kind == "endpoint":
            endpoint = await session.get(ModelEndpoint, pick.id)
            if endpoint is None or endpoint.user_id != player:
                raise LobbyNotReadyError(f"{names[player]}'s saved endpoint was deleted. Pick another model.")
        elif bilc.status(pick.device_id) != "idle" or bilc.offered_model(pick.device_id, pick.local_name) is None:
            raise LobbyNotReadyError(
                f"{names[player]}'s device isn't ready: run bilc run, and check it still offers {pick.name}.")

    if plan.judge is not None:
        judge = await session.get(ModelEndpoint, plan.judge.id)
        if judge is None or judge.user_id != plan.host_id:
            raise LobbyNotReadyError("The judge endpoint was deleted. Pick another judge.")

    topic_id = await save_topic(session, plan.topic, plan.game)
    if not service.still_planned(plan):
        raise LobbyNotReadyError("The lobby changed while starting. Try again.")
    match_id = uuid4()
    engine = build_engine(plan, match_id, topic_id, service, bilc)
    reserved = []
    for player, device_id in engine.devices.items():
        if not bilc.reserve(device_id, match_id, engine.device_models.get(player)):
            for done in reserved:
                bilc.release(done, match_id)
            raise LobbyNotReadyError("A device was just taken by another match. Try again.")
        reserved.append(device_id)
    for player in plan.players:
        matchmaker.assignments[player] = match_id
    matchmaker.start(engine)
    service.started(plan, match_id)
    return {"match_id": str(match_id)}


async def save_topic(session: AsyncSession, pick: TopicPick, game: str = "Debate") -> UUID | None:
    """The topic the engine plays: a listed one (still active), a typed one saved as a hidden custom
    topic, or None for a random one."""
    if pick.kind == "listed":
        topic = await TopicRepository(session).get_by_id(pick.topic_id)
        if topic is None or not topic.is_active:
            raise LobbyNotReadyError("That topic was removed. Pick another.")
        return topic.id
    if pick.kind == "custom":
        topic = Topic(**pick.topic, game=game, is_active=False, is_custom=True)
        session.add(topic)
        await session.commit()
        return topic.id
    return None


def build_engine(plan: StartPlan, match_id: UUID, topic_id: UUID | None, service: LobbyService,
                 bilc: BilcConnections) -> GameEngine:
    picks = dict(zip(plan.players, plan.picks))
    cloud = {player: pick.id for player, pick in picks.items() if pick.kind == "cloud"}
    devices = {player: pick.device_id for player, pick in picks.items() if pick.kind == "device"}
    device_models = {player: pick.local_name for player, pick in picks.items() if pick.kind == "device"}
    endpoints = {player: pick.id for player, pick in picks.items() if pick.kind == "endpoint"}
    model_id = next(iter(cloud.values()), BYOM_ARENA_ID)
    return GameEngine(
        match_id, plan.players, model_id,
        devices=devices, bilc=bilc, endpoints=endpoints, device_models=device_models, player_models=cloud,
        custom=True, topic_id=topic_id, may_watch=service.may_watch(plan.lobby_id), lobby_id=plan.lobby_id,
        game_type=get_game_type(plan.game),
        judge_endpoint=(plan.host_id, plan.judge.id) if plan.judge is not None else None,
    )
