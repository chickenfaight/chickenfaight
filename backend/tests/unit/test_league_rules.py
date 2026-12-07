"""League rules (US9): tiers, placement, the one-game demotion buffer, and what a tier unlocks."""
import pytest

from app.services.leagues import (
    CATALOGUE, PLACEMENT_K, STARTER_IDS, TIER_FLOORS, Tier, k_factor, next_league, tier_for, unlocks_through,
)


@pytest.mark.parametrize("elo, tier", [
    (0, Tier.BRONZE), (924, Tier.BRONZE), (925, Tier.SILVER), (1000, Tier.SILVER), (1049, Tier.SILVER),
    (1050, Tier.GOLD), (1150, Tier.PLATINUM), (1250, Tier.DIAMOND), (1399, Tier.DIAMOND), (1400, Tier.CHAMPION),
    (3000, Tier.CHAMPION),
])
def test_tier_floors(elo, tier):
    assert tier_for(elo) is tier


def test_floors_rise_and_a_new_player_starts_in_silver():
    floors = list(TIER_FLOORS.values())
    assert floors == sorted(floors) and len(set(floors)) == len(floors)
    assert tier_for(1000) is Tier.SILVER


def test_placement_hides_the_league_and_moves_elo_faster():
    assert [k_factor(games) for games in range(5)] == [PLACEMENT_K, PLACEMENT_K, PLACEMENT_K, 48, 48]
    assert next_league(None, False, 1300, 2).league is None
    assert next_league(None, False, 1300, 3).league is Tier.DIAMOND  # placed straight into a high tier


def test_promotion_is_immediate_and_clears_a_warning():
    assert next_league(Tier.SILVER, True, 1060, 10) == next_league(Tier.SILVER, False, 1060, 10)
    assert next_league(Tier.SILVER, True, 1060, 10).league is Tier.GOLD
    assert not next_league(Tier.SILVER, True, 1060, 10).at_risk


def test_one_game_buffer_before_a_demotion():
    warned = next_league(Tier.GOLD, False, 1040, 10)
    assert (warned.league, warned.at_risk) == (Tier.GOLD, True)
    recovered = next_league(Tier.GOLD, True, 1055, 11)
    assert (recovered.league, recovered.at_risk) == (Tier.GOLD, False)
    demoted = next_league(Tier.GOLD, True, 1030, 11)
    assert (demoted.league, demoted.at_risk) == (Tier.SILVER, False)


def test_six_starters_of_each_kind_and_three_frames_per_tier():
    starters = [item for item in CATALOGUE if item.id in STARTER_IDS]
    assert sum(item.kind == "title" for item in starters) == 6
    assert sum(item.kind == "frame" for item in starters) == 6
    for tier in Tier:
        assert sum(item.kind == "frame" and item.tier is tier for item in CATALOGUE) == 3
        for ladder in ("cloud", "byom"):
            assert sum(item.kind == "title" and item.tier is tier and item.ladder == ladder for item in CATALOGUE) == 1
    assert len({item.id for item in CATALOGUE}) == len(CATALOGUE)


def test_reaching_a_tier_unlocks_it_and_every_tier_below_on_that_ladder():
    unlocked = unlocks_through("byom", Tier.GOLD)
    assert "title.byom.gold" in unlocked and "title.byom.bronze" in unlocked
    assert "title.cloud.gold" not in unlocked and "title.byom.platinum" not in unlocked
    assert {"frame.gold.band", "frame.gold.crest", "frame.gold.aura", "frame.bronze.aura"} <= set(unlocked)
    assert not any(id.startswith("frame.platinum") for id in unlocked)
