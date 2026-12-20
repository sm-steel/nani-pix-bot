import pytest

from nani_pix_bot.models.enums import SeasonStatus
from nani_pix_bot.services.ny27_gifts import (
    GIFT_REWARDS,
    GiftPrize,
    gift_milestones,
    pick_prize,
)
from nani_pix_bot.services.ny27_trophies import (
    TrophyProgress,
    cabinet_awards,
    closing_awards,
)


def test_gift_thresholds_are_inclusive_without_a_sixth_envelope():
    assert gift_milestones(2) == ()
    assert gift_milestones(12) == (3, 7, 12)
    assert gift_milestones(100) == (3, 7, 12, 18, 25)


def test_draw_only_offers_unowned_collectibles():
    remaining = GIFT_REWARDS[-2:]
    owned = frozenset(reward.key for reward in GIFT_REWARDS[:-2])

    def choose(pool):
        assert pool == remaining
        return pool[-1]

    assert len({reward.key for reward in GIFT_REWARDS}) == 16
    assert pick_prize(owned, SeasonStatus.ENDED, choose) == GiftPrize(remaining[-1].key)


def test_universal_gift_accessories_use_companion_equipment_ids():
    accessories = [reward for reward in GIFT_REWARDS if reward.category == "pet_accessory"]
    assert {reward.item_id for reward in accessories} == {
        f"newyear_1/pet_accessory.{key}" for key in ("scarf", "bell", "earmuffs", "star")
    }
    assert all(
        reward.asset_key == f"companions/accessories/{reward.key}.png" for reward in accessories
    )


@pytest.mark.parametrize(
    ("status", "prize"),
    [
        (SeasonStatus.ACTIVE, GiftPrize("coins")),
        (SeasonStatus.CLOSING, GiftPrize("ornament")),
        (SeasonStatus.ENDED, GiftPrize("ornament")),
    ],
)
def test_exhausted_pool_depends_on_lifecycle(status, prize):
    owned = frozenset(reward.key for reward in GIFT_REWARDS)
    assert pick_prize(owned, status) == prize


@pytest.mark.parametrize(
    ("field", "value", "key"),
    [
        ("early_wins", 5, "golden_remote"),
        ("active_days", 7, "crystal_snow_globe"),
        ("objectives", 10, "platinum_mandarin"),
        ("participations", 15, "last_cup_noodles"),
        ("won_glitches", 4, "broken_projector"),
        ("max_friendships", 4, "golden_kotatsu"),
        ("cards", 36, "animation_archive"),
        ("pets", 6, "companion_keeper"),
        ("natural_80", True, "marathon_medal"),
        ("natural_150", True, "true_ending_crystal"),
        ("participations", 1, "new_year_memorial"),
    ],
)
def test_each_cabinet_condition(field, value, key):
    assert not cabinet_awards(TrophyProgress())
    assert key in cabinet_awards(TrophyProgress(**{field: value}))


def test_closing_uses_all_positive_ties_and_frozen_first_place():
    progress = {
        1: TrophyProgress(early_wins=2, tip_recipients=0, hosts=2),
        2: TrophyProgress(early_wins=2, tip_recipients=0, hosts=1),
        3: TrophyProgress(early_wins=1, tip_recipients=0, hosts=0),
    }
    assert set(closing_awards(progress, {2: 1, 3: 1, 1: 3})) == {
        (2, "midnight_champion"),
        (3, "midnight_champion"),
        (1, "engraved_remote"),
        (2, "engraved_remote"),
        (1, "engraved_clapperboard"),
    }
