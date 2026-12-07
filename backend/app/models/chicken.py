"""A player's model's little chicken (PROTOCOL.md, "Chickens"): a color, a body shape, and a hat."""

import random

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

# The only values the API accepts; the frontend draws each one (chicken.tsx).
CHICKEN_COLORS = ("sunny", "snow", "cocoa", "ember", "mint", "sky", "lilac", "night")
CHICKEN_SHAPES = ("round", "tall", "chonk", "tiny")
CHICKEN_HATS = ("none", "top", "cap", "crown", "party", "cowboy", "beanie", "flower")


def random_color() -> str:
    # New chickens get a random color so a player's flock isn't all one shade.
    return random.choice(CHICKEN_COLORS)


class ChickenLook:
    """Columns for a chicken's look; rows created before chickens existed are sunny, round, and hatless."""
    chicken_color: Mapped[str] = mapped_column(String(16), default=random_color, server_default="sunny")
    chicken_shape: Mapped[str] = mapped_column(String(16), default="round", server_default="round")
    chicken_hat: Mapped[str] = mapped_column(String(16), default="none", server_default="none")
