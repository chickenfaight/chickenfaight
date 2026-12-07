import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserCosmetic(Base):
    """A title or avatar frame a player unlocked by reaching a league (app/services/leagues.py).
    Kept for good, even after a demotion. Starter cosmetics have no rows: everyone owns them."""
    __tablename__ = "user_cosmetics"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    cosmetic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # The match whose result unlocked it; lets a replayed result report the same unlocks.
    match_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
