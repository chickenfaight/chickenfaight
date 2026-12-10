from datetime import date, datetime
from typing import Literal, Self, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, model_validator

from app.auth.admins import is_admin_user
from app.schemas.bilc import Chicken
from app.schemas.profile import ScoreAverages


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str | None
    tag: str | None
    username: str | None
    avatar_url: str | None

    @computed_field
    @property
    def is_admin(self) -> bool:
        """Whether this account has a grant, so clients can show admin pages."""
        return is_admin_user(self.id)


class ArenaStats(BaseModel):
    points: int
    debates_played: int
    wins: int
    win_rate: float | None
    recent_form: list[Literal["W", "L"]]


class UserPublic(BaseModel):
    """Fields anyone signed in may see. Never add email or other private data here."""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tag: str | None
    username: str | None
    avatar_url: str | None


LeagueTier = Literal["bronze", "silver", "gold", "platinum", "diamond", "champion"]


class Rating(BaseModel):
    ladder: str
    elo: int
    games_played: int
    wins: int
    losses: int
    # Leagues (US9): null while placing; `placement_left` counts the rated matches still to play.
    league: LeagueTier | None = None
    peak_league: LeagueTier | None = None
    league_at_risk: bool = False
    placement_left: int = 0

    @classmethod
    def of(cls, rating, ladder_slug: str) -> Self:
        from app.services.leagues import PLACEMENT_MATCHES
        return cls(
            ladder=ladder_slug, elo=rating.elo, games_played=rating.games_played,
            wins=rating.wins, losses=rating.losses, league=rating.league, peak_league=rating.peak_league,
            league_at_risk=rating.league_at_risk, placement_left=max(0, PLACEMENT_MATCHES - rating.games_played),
        )


class FriendshipStatus(BaseModel):
    """How a player relates to the caller."""
    is_friend: bool = False
    # A pending request between them: "sent" by the caller, or "received" from this player.
    friend_request: Literal["sent", "received"] | None = None


class UserProfile(UserPublic):
    ratings: list[Rating] = []
    # Whether this player has blocked the caller; then only `id`, `tag`, and `is_blocked` are real.
    read_blocked: bool = False
    # Whether this player and the caller are friends, and any pending request between them.
    is_friend: bool = False
    friend_request: Literal["sent", "received"] | None = None
    # Whether the caller has blocked this player
    is_blocked: bool = False
    # Daily-play rewards; `streak` already lapses to 0 after 48 hours without a finished match.
    points: int = 0
    streak: int = 0
    rank: int | None = None  # by points among tagged players
    score_averages: ScoreAverages | None = None
    # Equipped cosmetics: the title's name, and the avatar frame's ID (the frontend draws it).
    title: str | None = None
    frame: str | None = None
    # Their BYOM models, each as its chicken: models on their devices, then saved endpoints.
    models: list["ProfileModel"] = []


class ProfileModel(BaseModel):
    """A player's own model as anyone sees it on their profile: never a URL, key, or machine detail.
    `id` is the device model's or endpoint's, for its owner's Customize and Remove."""
    id: UUID
    kind: Literal["device", "endpoint"]
    name: str
    model: str
    chicken: Chicken
    device_name: str | None = None  # the device it runs on, for kind "device"
    # Its record in completed and forfeited matches since matches began recording it; voids count as neither.
    wins: int = 0
    losses: int = 0


UserProfile.model_rebuild()


class UserSearchPage(BaseModel):
    items: list[UserPublic]
    next_offset: int | None


class TagUpdate(BaseModel):
    # Format rules are checked in the service so rejections use PROTOCOL error codes.
    tag: str = Field(max_length=64)


class AccountUpdate(BaseModel):
    # Length and content rules are checked in the service so rejections use PROTOCOL error codes.
    username: str | None = Field(default=None, max_length=64)
    email: EmailStr | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply a username or email.")
        if "username" in self.model_fields_set and self.username is None:
            raise ValueError("Username cannot be null.")
        return self


class TagAvailability(BaseModel):
    available: bool
    code: str | None = None
    detail: str | None = None


class GoogleIdentity(BaseModel):
    sub: str
    email: str | None = None
    email_verified: bool = False
    name: str | None = None
    picture: str | None = None


class SignupData(BaseModel):
    tag: str = Field(max_length=64)  # tag and username rules are checked by the service
    username: str = Field(max_length=64)
    email: str | None = Field(default=None, max_length=320)
    password: str = Field(min_length=8, max_length=128)


class LoginData(BaseModel):
    tag: str = Field(max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TopicRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: str
    game: str = "Debate"
    topic: str
    pro_position: str
    con_position: str


class PromptSubmission(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class FriendsPage(BaseModel):
    items: list[UserPublic]
    next_offset: int | None


class Friend(UserPublic):
    online: bool = False  # PROTOCOL.md, "WebSocket — social"


class FriendList(BaseModel):
    items: list[Friend]
    next_offset: int | None


class ArenaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    kind: Literal["provided", "byom"] = "provided"
    provider_slug: str | None = None
    model_slug: str | None = None


class GameOption(BaseModel):
    id: str
    name: str
    description: str
    side_names: tuple[str, str]
    has_positions: bool
    topic_label: str
    output_label: str


class TipsMessage(BaseModel):
    role: Literal["user", "assistant"]  # never "system": only the server writes the system prompt
    content: str = Field(min_length=1, max_length=2000)


class TipsChatRequest(BaseModel):
    model_id: UUID
    messages: list[TipsMessage] = Field(min_length=1, max_length=20)


class TipsTip(BaseModel):
    tips: list[str]


class QueueRequest(BaseModel):
    model_id: UUID | None
    game: str = "Debate"
    daily: bool = False  # join today's daily-challenge queue for this model
    # The BYOM arena needs exactly one: a BILC device (its default model), one model on a device, or a
    # saved endpoint (BYOK); other arenas none.
    bilc_id: UUID | None = None
    bilc_model_id: UUID | None = None
    endpoint_id: UUID | None = None


type QueueMode = Literal["quick", "model", "daily", "byom"]


class QueueInfo(TypedDict):
    mode: QueueMode
    game: str
    model_id: str | None
    model_display_name: str | None
    joined_at: datetime
    elapsed_seconds: int
    # When the player may post an asynchronous challenge instead; None in queues that can't.
    async_available_at: datetime | None


class NotQueued(TypedDict):
    status: Literal["none"]


class WaitingInQueue(TypedDict):
    status: Literal["queued"]
    queue: QueueInfo


class Matched(TypedDict):
    status: Literal["matched"]
    match_id: str


type QueueStatus = NotQueued | WaitingInQueue | Matched


class AsyncChallengeRead(BaseModel):
    """The author's own asynchronous challenge; never its prompt."""
    id: UUID
    topic: TopicRead | None
    side: Literal["pro", "con"]
    model_display_name: str | None
    status: Literal["waiting", "in_play"]
    created_at: datetime
    expires_at: datetime


class OwnAsyncChallenge(BaseModel):
    challenge: AsyncChallengeRead | None


class NotificationRead(BaseModel):
    id: UUID
    kind: Literal["async_result", "async_expired", "async_interrupted"]
    match_id: UUID | None
    outcome: Literal["win", "loss", "void"] | None
    topic: str | None
    read: bool
    created_at: datetime


class NotificationsPage(BaseModel):
    items: list[NotificationRead]
    next_offset: int | None


class UnreadCount(BaseModel):
    count: int


class MarkNotificationsRead(BaseModel):
    ids: list[UUID] | None = Field(default=None, max_length=50)


class ChallengeTwist(BaseModel):
    title: str
    description: str
    max_chars: int | None


class ChallengeToday(BaseModel):
    day: date
    topic: "TopicRead | None"
    twist: ChallengeTwist
    reward_points: int
    completed: bool
    resets_at: datetime


class CosmeticRead(BaseModel):
    id: str
    kind: Literal["title", "frame"]
    name: str
    tier: LeagueTier | None  # null for starters
    ladder: Literal["cloud", "byom"] | None  # titles only
    owned: bool


class CosmeticsRead(BaseModel):
    items: list[CosmeticRead]
    title: str | None  # equipped IDs
    frame: str | None


class CosmeticsUpdate(BaseModel):
    """Equip a title or frame by ID, or null to show none; an omitted field is unchanged."""
    title: str | None = Field(default=None, max_length=64)
    frame: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply a title or frame.")
        return self


class EndpointRead(BaseModel):
    """A saved endpoint as its owner sees it. The API key is never returned, only whether one is saved."""
    id: UUID
    name: str
    base_url: str
    model: str
    has_key: bool
    last_tested_at: datetime | None
    last_test_ok: bool | None
    chicken: Chicken
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, endpoint) -> Self:
        return cls(
            id=endpoint.id, name=endpoint.name, base_url=endpoint.base_url, model=endpoint.model,
            has_key=endpoint.api_key_encrypted is not None, chicken=Chicken.of(endpoint), last_tested_at=endpoint.last_tested_at,
            last_test_ok=endpoint.last_test_ok, created_at=endpoint.created_at, updated_at=endpoint.updated_at,
        )


class EndpointCreate(BaseModel):
    # Content rules are checked in the service so rejections use PROTOCOL error codes.
    name: str = Field(max_length=200)
    base_url: str = Field(max_length=2048)
    model: str = Field(max_length=400)
    api_key: str | None = Field(default=None, max_length=1024)


class EndpointUpdate(BaseModel):
    """Omitted fields are unchanged; `api_key: null` removes the saved key."""
    name: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=400)
    api_key: str | None = Field(default=None, max_length=1024)
    chicken: Chicken | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one field.")
        for field in ("name", "base_url", "model", "chicken"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        return self


class EndpointCheck(BaseModel):
    ok: bool
    code: str | None
    detail: str
    latency_ms: int | None
