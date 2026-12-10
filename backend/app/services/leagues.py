"""Leagues (US9): tiers by Elo per ladder, placement, the one-game demotion buffer, and the cosmetics
(titles and avatar frames) a league unlocks. Pure rules; `record_match` applies them to saved results.
Values are documented in PROTOCOL.md ("Leagues")."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


class Tier(StrEnum):
    BRONZE = "bronze"
    SILVER = "silver"
    GOLD = "gold"
    PLATINUM = "platinum"
    DIAMOND = "diamond"
    CHAMPION = "champion"


TIERS: tuple[Tier, ...] = tuple(Tier)

# The lowest Elo of each tier. Elo is zero-sum around the 1000 start, and an established pool spreads
# with a standard deviation of roughly 150, so these floors put about 31% of rated players in Bronze,
# 32% Silver, 21% Gold, 11% Platinum, 4% Diamond and the top ~0.5% in Champion. A tier is 100-150
# points wide: four to six wins over even opponents at K = 48, and never more than ten wins in a row,
# since every win gains at least MIN_WIN_GAIN.
TIER_FLOORS: dict[Tier, int] = {
    Tier.BRONZE: 0,
    Tier.SILVER: 925,
    Tier.GOLD: 1050,
    Tier.PLATINUM: 1150,
    Tier.DIAMOND: 1250,
    Tier.CHAMPION: 1400,
}

# A player's league is hidden until they finish this many rated matches on a ladder; those matches
# move their Elo faster so they land near their true level.
PLACEMENT_MATCHES = 3
PLACEMENT_K = 64
K_FACTOR = 48
# Plain Elo gives almost nothing for beating a much lower-rated player, which in a small pool makes
# climbing a grind. A win always gains at least this much; losses follow plain Elo.
MIN_WIN_GAIN = 15

LadderKind = Literal["cloud", "byom"]


def rank(tier: Tier | str | None) -> int:
    """Tier order, -1 for none, so leagues compare as numbers."""
    return -1 if tier is None else TIERS.index(Tier(tier))


def tier_for(elo: int) -> Tier:
    return next(tier for tier in reversed(TIERS) if elo >= TIER_FLOORS[tier])


def k_factor(games_played: int) -> int:
    """K for a match, given the rated matches played before it."""
    return PLACEMENT_K if games_played < PLACEMENT_MATCHES else K_FACTOR


@dataclass(frozen=True)
class LeagueState:
    league: Tier | None
    at_risk: bool


def next_league(current: Tier | None, at_risk: bool, elo: int, games_played: int) -> LeagueState:
    """The league after a rated result. Promotion is immediate; dropping below the floor first only
    warns (`at_risk`), and the player is demoted if the next result leaves them below it too."""
    if games_played < PLACEMENT_MATCHES:
        return LeagueState(None, False)
    earned = tier_for(elo)
    if current is None or rank(earned) >= rank(current):
        return LeagueState(earned, False)
    if at_risk:
        return LeagueState(earned, False)
    return LeagueState(current, True)


# --- Cosmetics -------------------------------------------------------------------------------------
# Titles and avatar frames. Six of each are owned from the start; the rest unlock the first time a
# player reaches a tier and are kept for good, even after a demotion. IDs are stored, so never reuse
# or rename one; the frontend draws each frame by ID.

@dataclass(frozen=True)
class Cosmetic:
    id: str
    kind: Literal["title", "frame"]
    name: str
    tier: Tier | None = None          # None: a starter
    ladder: LadderKind | None = None  # titles are per ladder; frames unlock on either


STARTER_TITLES = (
    ("title.rookie", "Rookie"),
    ("title.debater", "Debater"),
    ("title.contrarian", "Contrarian"),
    ("title.devils-advocate", "Devil's Advocate"),
    ("title.wordsmith", "Wordsmith"),
    ("title.free-thinker", "Free Thinker"),
)

STARTER_FRAMES = (
    ("frame.plain", "Plain"),
    ("frame.ember", "Ember"),
    ("frame.sky", "Sky"),
    ("frame.sun", "Sun"),
    ("frame.dashed", "Dashed"),
    ("frame.twin", "Twin"),
)

# Three frames per tier: a metal band, a crest with the tier's emblem, and a living aura.
FRAME_STYLES = (("band", "Band"), ("crest", "Crest"), ("aura", "Aura"))

LADDER_TITLE_SUFFIX: dict[LadderKind, str] = {"cloud": "Debater", "byom": "Builder"}
LADDER_CHAMPION_TITLE: dict[LadderKind, str] = {"cloud": "Provided Model Champion", "byom": "BYOM Champion"}


def _tier_title(ladder: LadderKind, tier: Tier) -> Cosmetic:
    name = LADDER_CHAMPION_TITLE[ladder] if tier is Tier.CHAMPION else f"{tier.value.title()} {LADDER_TITLE_SUFFIX[ladder]}"
    return Cosmetic(f"title.{ladder}.{tier.value}", "title", name, tier, ladder)


def _build_catalogue() -> tuple[Cosmetic, ...]:
    items = [Cosmetic(id, "title", name) for id, name in STARTER_TITLES]
    items += [_tier_title(ladder, tier) for ladder in ("cloud", "byom") for tier in TIERS]
    items += [Cosmetic(id, "frame", name) for id, name in STARTER_FRAMES]
    items += [
        Cosmetic(f"frame.{tier.value}.{style}", "frame", f"{tier.value.title()} {label}", tier)
        for tier in TIERS for style, label in FRAME_STYLES
    ]
    return tuple(items)


CATALOGUE: tuple[Cosmetic, ...] = _build_catalogue()
COSMETICS: dict[str, Cosmetic] = {item.id: item for item in CATALOGUE}
STARTER_IDS: frozenset[str] = frozenset(item.id for item in CATALOGUE if item.tier is None)


def unlocks_through(ladder: LadderKind, tier: Tier) -> list[str]:
    """Everything reaching `tier` on `ladder` earns: that tier and every tier below it (a player
    placed straight into Gold has passed Bronze and Silver)."""
    reached = TIERS[: rank(tier) + 1]
    return [
        item.id for item in CATALOGUE
        if item.tier in reached and (item.kind == "frame" or item.ladder == ladder)
    ]


def title_name(title_id: str | None) -> str | None:
    item = COSMETICS.get(title_id) if title_id else None
    return item.name if item is not None and item.kind == "title" else None
