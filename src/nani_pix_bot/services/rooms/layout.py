"""Permanent room placements and validation shared by previews and saves."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from nani_pix_bot.services.rooms.catalogue import FURNITURE, Slot

DEFAULT_LAYOUT = MappingProxyType(
    {item.slot: key for key, item in FURNITURE.items() if not (item.price or item.participations)}
)
STARTER_ITEMS = frozenset(DEFAULT_LAYOUT.values())

_PAIRED_SLOTS = {Slot.POSTER_2: Slot.POSTER_1, Slot.TROPHY_2: Slot.TROPHY_1}
_EDITABLE_SLOTS = frozenset(Slot) - {Slot.PET}


class EditError(ValueError):
    """The operation cannot be applied to this room."""


@dataclass(frozen=True)
class Room:
    """A player's saved placements at one revision."""

    owner_id: int
    revision: int
    layout: Mapping[Slot, str]

    @classmethod
    def initial(cls, owner_id: int) -> "Room":
        """The layout and revision to persist on first access."""
        return cls(owner_id, 0, DEFAULT_LAYOUT)


def family(slot: Slot) -> Slot:
    """The canonical slot for items that fit in either position of a pair."""
    return _PAIRED_SLOTS.get(slot, slot)


def _validate_item(slot: Slot, item_id: str, owned: Mapping[str, Slot]) -> None:
    furniture = FURNITURE.get(item_id)
    if furniture is not None and furniture.slot != slot:
        raise EditError("slot")
    if item_id in STARTER_ITEMS:
        return
    if item_id not in owned:
        raise EditError("unowned")
    if family(owned[item_id]) != family(slot):
        raise EditError("slot")


def _validate(layout: Mapping[Slot, str], owned: Mapping[str, Slot]) -> None:
    if not DEFAULT_LAYOUT.keys() <= layout.keys():
        raise EditError("slot")
    for slot, item_id in layout.items():
        if slot not in _EDITABLE_SLOTS:
            raise EditError("slot")
        _validate_item(slot, item_id, owned)
    if Slot.POSTER_1 in layout and layout[Slot.POSTER_1] == layout.get(Slot.POSTER_2):
        raise EditError("duplicate")


def change(
    layout: Mapping[Slot, str], slot: Slot | str, item_id: str | None, owned: Mapping[str, Slot]
) -> dict[Slot, str]:
    """Preview one placement without mutating the saved layout."""
    try:
        slot = Slot(slot)
    except ValueError as error:
        raise EditError("slot") from error
    if slot == Slot.PET:
        raise EditError("slot")
    draft = dict(layout)
    if item_id is None:
        draft.pop(slot, None)
    else:
        draft[slot] = item_id
    _validate(draft, owned)
    return draft


def reset() -> dict[Slot, str]:
    """Preview starter placements and clear the display slots."""
    return dict(DEFAULT_LAYOUT)


def validate_save(
    room: Room, actor_id: int, revision: int, draft: Mapping[Slot, str], owned: Mapping[str, Slot]
) -> bool:
    """Validate a save and report whether it changes the layout."""
    if actor_id != room.owner_id:
        raise EditError("owner")
    if revision != room.revision:
        raise EditError("stale")
    _validate(draft, owned)
    return draft != room.layout
