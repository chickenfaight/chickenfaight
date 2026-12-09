"""Asynchronous challenges (PROTOCOL.md, "Asynchronous challenges"): posting, answering, withdrawing, and
expiring them. The matchmaker and engines decide when; this module owns the rows and their prompts."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AsyncChallenge, AsyncChallengeStatus, Model, Notification, NotificationKind, Topic, UserBlock
from app.schemas.schemas import AsyncChallengeRead, TopicRead
from app.services import prompt_secrets
from app.services.exceptions import AsyncInPlayError

logger = logging.getLogger(__name__)

# A posted challenge waits this long for an opponent.
EXPIRY = timedelta(hours=12)
# A match lasts minutes; one taken this long ago that never reported a result was interrupted.
STALE_CLAIM = timedelta(minutes=20)


@dataclass(frozen=True)
class ClaimedChallenge:
    """A challenge an opponent is about to answer, with its author's prompt decrypted for the engine."""
    id: UUID
    host: UUID
    side: str
    prompt: str
    model_id: UUID
    topic_id: UUID


def now() -> datetime:
    return datetime.now(UTC)


class AsyncChallengeService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_own(self, user_id: UUID) -> AsyncChallenge | None:
        return await self.session.scalar(select(AsyncChallenge).where(AsyncChallenge.user_id == user_id))

    async def read_own(self, user_id: UUID) -> AsyncChallengeRead | None:
        """The author's challenge as they may see it: everything but the prompt."""
        challenge = await self.get_own(user_id)
        if challenge is None:
            return None
        topic = await self.session.get(Topic, challenge.topic_id) if challenge.topic_id else None
        model = await self.session.get(Model, challenge.model_id) if challenge.model_id else None
        return AsyncChallengeRead(
            id=challenge.id, topic=TopicRead.model_validate(topic) if topic else None, side=challenge.side,
            model_display_name=model.display_name if model else None, status=challenge.status,
            created_at=challenge.created_at, expires_at=challenge.expires_at,
        )

    async def post(self, *, challenge_id: UUID, user_id: UUID, model_id: UUID, topic_id: UUID, side: str,
                   prompt: str) -> datetime:
        """Store a challenge; returns when it expires. Raises IntegrityError if the author has one already."""
        expires_at = now() + EXPIRY
        async with self.session.begin():
            self.session.add(AsyncChallenge(
                id=challenge_id, user_id=user_id, model_id=model_id, topic_id=topic_id, side=side,
                prompt_encrypted=prompt_secrets.encrypt(prompt, challenge_id=challenge_id, user_id=user_id),
                status=AsyncChallengeStatus.WAITING, expires_at=expires_at,
            ))
        return expires_at

    async def withdraw(self, user_id: UUID) -> None:
        """Delete the author's waiting challenge with its prompt; nothing if there is none. A request's
        session may already be in a transaction, so this finishes it with commit()."""
        deleted = await self.session.scalar(
            delete(AsyncChallenge)
            .where(AsyncChallenge.user_id == user_id, AsyncChallenge.status == AsyncChallengeStatus.WAITING)
            .returning(AsyncChallenge.id))
        in_play = deleted is None and await self.get_own(user_id) is not None
        await self.session.commit()
        if in_play:
            raise AsyncInPlayError()

    async def claim_for(self, user_id: UUID) -> ClaimedChallenge | None:
        """Take the oldest challenge `user_id` may answer: not theirs, no block either way, model active,
        topic present, not expired. Marks it in play."""
        blocked = exists().where(or_(
            and_(UserBlock.user_id == AsyncChallenge.user_id, UserBlock.blocked_id == user_id),
            and_(UserBlock.user_id == user_id, UserBlock.blocked_id == AsyncChallenge.user_id),
        ))
        statement = (
            select(AsyncChallenge)
            .join(Model, Model.id == AsyncChallenge.model_id)
            .join(Topic, Topic.id == AsyncChallenge.topic_id)
            .where(
                AsyncChallenge.status == AsyncChallengeStatus.WAITING,
                AsyncChallenge.user_id != user_id,
                AsyncChallenge.expires_at > now(),
                Model.is_active.is_(True),
                ~blocked,
            )
            .order_by(AsyncChallenge.created_at, AsyncChallenge.id)
            .limit(1)
            .with_for_update(of=AsyncChallenge, skip_locked=True)
        )
        async with self.session.begin():
            challenge = await self.session.scalar(statement)
            if challenge is None:
                return None
            try:
                prompt = prompt_secrets.decrypt(challenge.prompt_encrypted, challenge_id=challenge.id,
                                                user_id=challenge.user_id)
            except prompt_secrets.PromptSecretError:
                # The secret changed since it was posted: it can never be played.
                logger.warning("Async challenge %s: couldn't decrypt its prompt; giving it up", challenge.id)
                await self._give_up(challenge, NotificationKind.ASYNC_INTERRUPTED)
                return None
            challenge.status = AsyncChallengeStatus.IN_PLAY
            challenge.claimed_by = user_id
            challenge.claimed_at = now()
            return ClaimedChallenge(challenge.id, challenge.user_id, challenge.side, prompt,
                                    challenge.model_id, challenge.topic_id)

    async def release(self, challenge_id: UUID) -> None:
        """Put a claimed challenge back to wait, when its opponent left before the match started."""
        async with self.session.begin():
            await self.session.execute(
                update(AsyncChallenge)
                .where(AsyncChallenge.id == challenge_id, AsyncChallenge.status == AsyncChallengeStatus.IN_PLAY)
                .values(status=AsyncChallengeStatus.WAITING, claimed_by=None, claimed_at=None)
            )

    async def sweep(self, running: set[UUID] = frozenset()) -> int:
        """Delete expired challenges, and in-play ones whose match never reported (unless its engine in
        `running` is still going), telling each author. Returns how many."""
        moment = now()
        async with self.session.begin():
            stale = await self.session.scalars(
                select(AsyncChallenge).where(or_(
                    and_(AsyncChallenge.status == AsyncChallengeStatus.WAITING, AsyncChallenge.expires_at <= moment),
                    and_(AsyncChallenge.status == AsyncChallengeStatus.IN_PLAY,
                         AsyncChallenge.claimed_at <= moment - STALE_CLAIM),
                )).with_for_update(skip_locked=True)
            )
            count = 0
            for challenge in stale.all():
                if challenge.id in running:
                    continue
                await self._give_up(challenge, NotificationKind.ASYNC_EXPIRED
                                    if challenge.status == AsyncChallengeStatus.WAITING
                                    else NotificationKind.ASYNC_INTERRUPTED)
                count += 1
        return count

    async def _give_up(self, challenge: AsyncChallenge, kind: NotificationKind) -> None:
        topic = await self.session.get(Topic, challenge.topic_id) if challenge.topic_id else None
        self.session.add(Notification(user_id=challenge.user_id, kind=kind, topic=topic.topic if topic else None))
        await self.session.delete(challenge)


async def finish_challenge(session: AsyncSession, match_id: UUID, result: dict, sides: dict[UUID, str],
                           topic: str | None) -> None:
    """Inside a match's result transaction: delete its challenge, if it answered one, and tell the
    challenge's author how it went. Nothing for an ordinary match."""
    host = await session.scalar(
        delete(AsyncChallenge).where(AsyncChallenge.id == match_id).returning(AsyncChallenge.user_id))
    if host is None or host not in sides:
        return
    winner = result.get("winner")
    outcome = "void" if result.get("status") == "voided" or winner is None else (
        "win" if sides[host] == winner else "loss")
    session.add(Notification(user_id=host, kind=NotificationKind.ASYNC_RESULT, match_id=match_id,
                             outcome=outcome, topic=topic))
