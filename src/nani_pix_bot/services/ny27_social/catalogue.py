"""Stable New Year social content IDs and level thresholds."""

from bisect import bisect_right
from pathlib import Path

RUN_ID = "newyear_1"
ALBUM_ITEM_PREFIX = f"{RUN_ID}/album_card."
ALBUM_ITEM_IDS = frozenset(f"{ALBUM_ITEM_PREFIX}{index:02}" for index in range(1, 37))
ART = Path(__file__).resolve().parents[2] / "assets" / "seasons" / RUN_ID
PETS = ("mochi", "mikan", "yuki", "glitch", "kotatsu", "hoshi")
UNLOCKS = dict(zip(PETS, (1, 5, 3, 4, 3, 36), strict=True))
BOND = (0, 3, 8, 15, 30)
FRIENDS = ("nani", "hina", "rei", "souta")
FRIENDSHIP = (0, 5, 12, 25, 40)
BOND_ACCESSORIES = dict(
    zip(PETS, ("bow", "blossom", "crystal", "antenna", "blanket", "comet"), strict=True)
)
SHOP_ACCESSORIES = dict(
    zip(PETS, ("beret", "leaf_crown", "mittens", "visor", "cape", "halo"), strict=True)
)
UNIVERSAL_ACCESSORIES = ("scarf", "bell", "earmuffs", "star")


def accessory_pets(accessory: str) -> tuple[str, ...]:
    """Return all companions that can wear this accessory."""
    if accessory in UNIVERSAL_ACCESSORIES:
        return PETS
    return tuple(pet for pet in PETS if accessory in (BOND_ACCESSORIES[pet], SHOP_ACCESSORIES[pet]))


def level(points: int, thresholds: tuple[int, ...]) -> int:
    """Return the one-based level earned at the supplied point total."""
    return bisect_right(thresholds, points)
