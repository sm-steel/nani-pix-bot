"""Furniture IDs, acquisition rules and registered PNG asset keys."""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class Slot(StrEnum):
    """Permanent placement keys. Pet equipment is supplied separately."""

    WALLPAPER = "wallpaper"
    FLOOR = "floor"
    TABLE = "table"
    SEATING = "seating"
    SCREEN = "screen"
    SHELF = "shelf"
    LIGHT = "light"
    DECORATION = "decor"
    BED = "bed"
    SEASONAL_PROP = "seasonal"
    POSTER_1 = "poster_1"
    POSTER_2 = "poster_2"
    PORTRAIT = "portrait"
    TROPHY_1 = "trophy_1"
    TROPHY_2 = "trophy_2"
    PET = "pet"


_ROWS = {
    Slot.WALLPAPER: "cream indigo sunrise snow",
    Slot.FLOOR: "wood tatami checker",
    Slot.TABLE: "desk low_table kotatsu cafe",
    Slot.SEATING: "cushion beanbag sofa gaming_chair",
    Slot.SCREEN: "crt projector widescreen",
    Slot.SHELF: "pine manga glass trophy",
    Slot.LIGHT: "desk_lamp stars lanterns neon",
    Slot.DECORATION: "cactus bonsai plush_fox clock globe figurines",
    Slot.BED: "basket cloud moon tent",
    Slot.SEASONAL_PROP: "paper_star mandarin_bowl wreath snowman gift_stack illuminated_tree",
}


@dataclass(frozen=True)
class Furniture:
    """One furnishing. A zero price and threshold designate a starter item."""

    slot: Slot
    key: str
    price: int = 0
    participations: int = 0

    @property
    def item_id(self) -> str:
        """Permanent owned-item ID."""
        return f"newyear_1/room_furniture.{self.slot}.{self.key}"

    @property
    def asset_key(self) -> str:
        """Registered 1600 by 900 RGBA layer relative to the season assets."""
        return f"rooms/{self.slot}/{self.key}.png"


def _row(slot: Slot, keys: str) -> list[Furniture]:
    starter, shop, *earned = keys.split()
    items = [Furniture(slot, starter), Furniture(slot, shop, price=40)]
    if slot in (Slot.WALLPAPER, Slot.TABLE):
        items.append(Furniture(slot, earned.pop(0), price=100))
    items.extend(Furniture(slot, key, participations=3 * n) for n, key in enumerate(earned, 1))
    return items


FURNITURE = MappingProxyType(
    {item.item_id: item for slot, keys in _ROWS.items() for item in _row(slot, keys)}
)


def participation_unlocks(completed: int) -> frozenset[str]:
    """Cumulative furniture entitlements for distinct New Year participations."""
    return frozenset(key for key, item in FURNITURE.items() if 0 < item.participations <= completed)
