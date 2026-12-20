from collections import Counter

import pytest

from nani_pix_bot.models.enums import Rarity
from nani_pix_bot.services import i18n
from nani_pix_bot.services.achievements.newyear_catalogue import SLOTS


def test_catalogue_shape():
    assert len(SLOTS) == len({slot.definition.key for slot in SLOTS}) == 72
    assert len({slot.emblem for slot in SLOTS}) == 72
    assert set(Counter(slot.category for slot in SLOTS).values()) == {8}
    assert sum(len(slot.definition.tiers) for slot in SLOTS) == 108
    assert sum(slot.definition.hidden for slot in SLOTS) == 18
    assert Counter(
        rarity
        for slot in SLOTS
        if slot.definition.pays_currency
        for rarity in slot.definition.rarities
    ) == {Rarity.SILVER: 6, Rarity.GOLD: 6}


@pytest.mark.parametrize("language", ["EN", "RU"])
def test_catalogue_translations(language):
    for slot in SLOTS:
        assert f"achievement.{slot.definition.key}.name" in i18n._load(language.lower())
        assert f"achievement.{slot.definition.key}.desc" in i18n._load(language.lower())
