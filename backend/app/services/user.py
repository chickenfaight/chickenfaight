from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select, update

import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from app.models.avatar import Avatar
from app.models.endpoint import ModelEndpoint
from app.models.match import Match, MatchParticipant, MatchStatus
from app.repositories.bilc import BilcRepository
from app.schemas.bilc import Chicken
from app.schemas.schemas import ProfileModel
from app.models.user import User
from app.models.ladder_rating import Ladder, Rating as RatingM
from app.services.leagues import title_name
from app.repositories.friend import FriendRepository
from app.repositories.user import UserRepository
from app.schemas import (
    AccountUpdate,
    GoogleIdentity,
    UserProfile,
    UserPublic,
    TagAvailability,
    UserSearchPage,
    LoginData,
    SignupData,
    Rating,
)
from app.schemas.profile import CategoryScoreAverages, ScoreAverages
from app.services.exceptions import (
    UserNotFoundError,
    TagAlreadySetError,
    TagError,
    TagRequiredError,
    TagTakenError,
    InvalidCredentialsError,
)
from app.auth.passwords import hash_password, verify_password
from app.services.rewards import effective_streak, points_rank
from app.services.tags import validate_tag
from app.services.usernames import validate_username


def require_tag(user: User) -> None:
    if user.tag is None:
        raise TagRequiredError()


class UserService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserRepository(session)

    async def sign_in_with_google(self, identity: GoogleIdentity) -> User:
        async with self.session.begin():
            user = await self.users.get_by_google_sub(identity.sub)

            if user is None:
                # Import the editable username and email only when creating the account.
                name = (identity.name or "").strip()[:32] or None
                user = User(google_sub=identity.sub, username=name, email=identity.email)
                self.users.add(user)

            # Refresh the Google picture unless the user uploaded their own.
            if user.id is None or await self.session.get(Avatar, user.id) is None:
                user.avatar_url = identity.picture

            await self.session.flush()

        return user

    async def create_account(self, data: SignupData) -> User:
        """A password account with its tag set at creation; tag rules match `claim_tag`."""
        validate_tag(data.tag)
        username = validate_username(data.username)
        salt, password_hash = hash_password(data.password)
        try:
            async with self.session.begin():
                if await self.users.get_by_tag(data.tag) is not None:
                    raise TagTakenError()
                user = User(tag=data.tag, username=username, email=data.email,
                            password_salt=salt, password_hash=password_hash)
                self.users.add(user)
                await self.session.flush()
        except IntegrityError:
            # Another signup took the tag between the check and the insert.
            raise TagTakenError() from None
        return user

    async def sign_in_with_password(
        self, data: LoginData, *, before_verify: Callable[[UUID | None], None] | None = None,
    ) -> User:
        async with self.session.begin():
            user = await self.users.get_by_tag(data.tag)
        if before_verify is not None:
            before_verify(user.id if user is not None else None)
        if user is None:
            verify_password(data.password, None, None)  # same work as a real check
            raise InvalidCredentialsError()
        if not verify_password(data.password, user.password_salt, user.password_hash):
            raise InvalidCredentialsError()
        return user

    async def check_tag_availability(self, tag: str) -> TagAvailability:
        try:
            validate_tag(tag)
            if await self.users.get_by_tag(tag) is not None:
                raise TagTakenError()
        except TagError as error:
            return TagAvailability(available=False, code=error.code, detail=error.detail)
        return TagAvailability(available=True)

    async def get_by_tag(self, tag: str) -> User:
        user = await self.users.get_by_tag(tag)
        if user is None:
            raise UserNotFoundError()
        return user

    async def get_profile(self, viewer: User, tag: str) -> UserProfile:
        """A player's public profile, as seen by `viewer`."""
        user = await self.get_by_tag(tag)
        friends = FriendRepository(self.session)
        is_blocked = await friends.is_blocked(blocker_id=viewer.id, blocked_id=user.id)
        if await friends.is_blocked(blocker_id=user.id, blocked_id=viewer.id):
            # The viewer is blocked: only the ID and tag (public through search anyway), so they
            # can still block back or lift their own block, and nothing else of the blocker's.
            return UserProfile(
                id=user.id, tag=user.tag, username=None, avatar_url=None,
                read_blocked=True, is_blocked=is_blocked,
            )
        is_friend = await friends.is_friend(viewer.id, user.id)
        friend_request = None
        if await friends.request_exists(viewer.id, user.id):
            friend_request = "sent"
        elif await friends.request_exists(user.id, viewer.id):
            friend_request = "received"
        
        # Fetch ratings only for the profile being requested
        statement = (
            select(RatingM, Ladder.slug).join(Ladder, Ladder.id == RatingM.ladder_id)
            .where(RatingM.user_id == user.id).order_by(Ladder.kind.desc())  # cloud, then BYOM
        )
        ratingsclean = [Rating.of(rating, slug) for rating, slug in (await self.session.execute(statement)).all()]

        match_count, categories = await self.users.score_averages(user.id)
        score_averages = ScoreAverages(
            match_count=match_count, total=sum(categories.values()),
            categories=CategoryScoreAverages.model_validate(categories),
        ) if match_count else None

        return UserProfile.model_validate(user).model_copy(update={
            "is_friend": is_friend,
            "is_blocked": is_blocked,
            "friend_request": friend_request,
            "streak": effective_streak(user, datetime.now(UTC)),
            "rank": await points_rank(self.session, user),
            "ratings": ratingsclean,
            "score_averages": score_averages,
            "title": title_name(user.title_id),
            "frame": user.frame_id,
            "models": await self.public_models(user.id),
        })

    async def public_models(self, user_id: UUID) -> list[ProfileModel]:
        """A player's BYOM models for their profile: each offered model on their unrevoked devices, then
        their saved endpoints, with each one's win/loss record. Names, model IDs, and chickens only;
        never a URL, key, or platform."""
        repository = BilcRepository(self.session)
        devices = {device.id: device for device in await repository.list_active(user_id)}
        device_models = await repository.list_models(list(devices))
        endpoints = list(await self.session.scalars(
            select(ModelEndpoint).where(ModelEndpoint.user_id == user_id).order_by(ModelEndpoint.created_at)
        ))
        records = await self.model_records(MatchParticipant.bilc_model_id, [model.id for model in device_models])
        records |= await self.model_records(MatchParticipant.endpoint_id, [endpoint.id for endpoint in endpoints])
        models = [
            ProfileModel(
                id=model.id, kind="device", name=model.display_name or model.local_name, model=model.local_name,
                chicken=Chicken.of(model), device_name=devices[model.device_id].name, **records.get(model.id, {}),
            )
            for model in device_models
        ]
        return models + [
            ProfileModel(id=endpoint.id, kind="endpoint", name=endpoint.name, model=endpoint.model,
                         chicken=Chicken.of(endpoint), **records.get(endpoint.id, {}))
            for endpoint in endpoints
        ]

    async def model_records(self, column, ids: list[UUID]) -> dict[UUID, dict[str, int]]:
        """Wins and losses by model ID, from decided matches (completed or forfeited) only."""
        if not ids:
            return {}
        won = Match.winner_side == MatchParticipant.side
        rows = await self.session.execute(
            select(column, func.count().filter(won), func.count().filter(~won))
            .join(Match, Match.id == MatchParticipant.match_id)
            .where(column.in_(ids), Match.status.in_((MatchStatus.COMPLETED, MatchStatus.FORFEITED)),
                   Match.winner_side.is_not(None))
            .group_by(column)
        )
        return {model_id: {"wins": wins, "losses": losses} for model_id, wins, losses in rows}

    async def search(self, query: str, limit: int, offset: int) -> UserSearchPage:
        query = query.strip()
        if not query:
            return UserSearchPage(items=[], next_offset=None)
        # Fetch one extra row to learn whether another page exists.
        found = await self.users.search(query, limit + 1, offset)
        return UserSearchPage(
            items=[UserPublic.model_validate(user) for user in found[:limit]],
            next_offset=offset + limit if len(found) > limit else None,
        )

    async def set_avatar(self, user: User, image: bytes) -> User:
        """Store an already-processed picture and point `avatar_url` at it; the version in the URL
        changes on every upload so browsers never show a stale cached image."""
        avatar = await self.session.get(Avatar, user.id)
        if avatar is None:
            self.session.add(Avatar(user_id=user.id, image=image))
        else:
            avatar.image = image
        user.avatar_url = f"/v1/users/{user.id}/avatar?v={secrets.token_hex(4)}"
        # Loading the session user already began this session's transaction.
        await self.session.commit()
        return user

    async def remove_avatar(self, user: User) -> User:
        """Drop the uploaded picture; the Google picture returns at the next Google sign-in."""
        avatar = await self.session.get(Avatar, user.id)
        if avatar is not None:
            await self.session.delete(avatar)
        user.avatar_url = None
        await self.session.commit()
        return user

    async def get_avatar_image(self, user_id: UUID) -> bytes:
        avatar = await self.session.get(Avatar, user_id)
        if avatar is None:
            raise UserNotFoundError("No picture for that player.")
        return avatar.image

    async def delete_account(self, user: User) -> None:
        """Delete the user row. Sessions and friendships (both directions) go with it via
        ON DELETE CASCADE; nothing else stores user data yet."""
        await self.session.delete(user)
        # Loading the session user already began this session's transaction.
        await self.session.commit()

    async def update_account(self, user: User, data: AccountUpdate) -> User:
        if data.username is not None:
            user.username = validate_username(data.username)
        if "email" in data.model_fields_set:
            user.email = data.email
        # Loading the session user already began this session's transaction.
        await self.session.commit()
        return user

    async def claim_tag(self, user: User, tag: str) -> User:
        """Set the caller's permanent tag. Raises if invalid, taken, or already set."""
        if user.tag is not None:
            raise TagAlreadySetError()
        validate_tag(tag)

        # Loading the session user already began this session's transaction,
        # so finish it explicitly instead of opening one with `begin()`.
        try:
            claimed = await self.users.set_tag_if_unset(user.id, tag)
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise TagTakenError() from None

        if claimed is None:
            raise TagAlreadySetError()
        return claimed
