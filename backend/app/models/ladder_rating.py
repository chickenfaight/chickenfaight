import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, func, Uuid, String, JSON, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.services.leagues import Tier

DEFAULT_ELO = 1000

# The two ladders (US9): every cloud model shares one rating; BILC devices and saved endpoints share the other.
CLOUD_LADDER_SLUG = "cloud-arena"
BYOM_LADDER_SLUG = "byom-arena"


def tier_column(name: str) -> Enum:
    # VARCHAR + CHECK (BACKEND.md), like the match enums.
    return Enum(Tier, values_callable=lambda e: [m.value for m in e], native_enum=False,
                create_constraint=True, validate_strings=True, name=name, length=16)


class Ladder(Base):
    __tablename__ = "ladders"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(50))  # 'cloud' or 'byom'
    provider_model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    provider_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

class Rating(Base):
    __tablename__ = "ratings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ladder_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ladders.id", ondelete="CASCADE"), primary_key=True, index=True)

    elo: Mapped[int] = mapped_column(default=DEFAULT_ELO, server_default=text(str(DEFAULT_ELO)))
    games_played: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    wins: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    losses: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # Null until placement is over (app/services/leagues.py). `league_at_risk`: below the league's floor
    # once already, so the next result below it demotes. `peak_league` never goes down.
    league: Mapped[Tier | None] = mapped_column(tier_column("rating_league"), nullable=True)
    league_at_risk: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    peak_league: Mapped[Tier | None] = mapped_column(tier_column("rating_peak_league"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
