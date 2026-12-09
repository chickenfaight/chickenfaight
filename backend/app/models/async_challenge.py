import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.match import Side, _enum


class AsyncChallengeStatus(StrEnum):
    WAITING = "waiting"  # posted, waiting for an opponent
    IN_PLAY = "in_play"  # an opponent is answering it right now


class AsyncChallenge(Base):
    """A player's posted asynchronous challenge (PROTOCOL.md, "Asynchronous challenges"): their side and
    prompt, waiting for an opponent. The one place a player prompt is stored: encrypted
    (`app/services/prompt_secrets.py`), and deleted with the row when its match is recorded, it expires,
    or its author withdraws it."""
    __tablename__ = "async_challenges"

    # Also the ID of the match that answers it, and of the one-player match that posted it.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # Unique: one waiting challenge per player.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    # The model the author plays. A challenge whose model or topic is gone can't be answered and expires.
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("models.id", ondelete="SET NULL"), index=True)
    topic_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"), index=True)
    side: Mapped[Side] = mapped_column(_enum(Side, "async_challenge_side"))
    prompt_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[AsyncChallengeStatus] = mapped_column(
        _enum(AsyncChallengeStatus, "async_challenge_status"), default=AsyncChallengeStatus.WAITING)
    claimed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationKind(StrEnum):
    ASYNC_RESULT = "async_result"            # someone answered the player's challenge; `match_id` is the result
    ASYNC_EXPIRED = "async_expired"          # nobody answered it in time
    ASYNC_INTERRUPTED = "async_interrupted"  # its match never reported a result (the server stopped)


class Notification(Base):
    """Something that happened to a player while they weren't watching. Visible only to them."""
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[NotificationKind] = mapped_column(_enum(NotificationKind, "notification_kind"))
    match_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), index=True)
    # The player's outcome for `async_result`: "win", "loss", or "void".
    outcome: Mapped[str | None] = mapped_column(String(8))
    # The debate's topic text, kept so the notification still reads well if the topic is removed.
    topic: Mapped[str | None] = mapped_column(String(255))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
