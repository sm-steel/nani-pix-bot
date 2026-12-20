from collections import Counter

import pytest

from nani_pix_bot.services.rooms.catalogue import FURNITURE, Slot, participation_unlocks
from nani_pix_bot.services.rooms.layout import (
    DEFAULT_LAYOUT,
    STARTER_ITEMS,
    EditError,
    Room,
    change,
    reset,
    validate_save,
)


def test_catalogue_and_unlocks():
    assert len(FURNITURE) == 42
    assert len(STARTER_ITEMS) == 10
    assert Counter(item.price for item in FURNITURE.values() if item.price) == {40: 10, 100: 2}
    assert len(participation_unlocks(15)) == 20
    assert len(participation_unlocks(2)) == 0
    assert participation_unlocks(3) < participation_unlocks(6) < participation_unlocks(15)


def test_layout_rejects_wrong_slot_unowned_and_duplicated_art():
    room = Room.initial(12)
    with pytest.raises(EditError, match="slot"):
        change(room.layout, "unknown", None, {})
    with pytest.raises(EditError, match="unowned"):
        change(room.layout, Slot.FLOOR, "newyear_1/room_furniture.floor.tatami", {})
    with pytest.raises(EditError, match="slot"):
        change(room.layout, Slot.FLOOR, next(iter(STARTER_ITEMS - {room.layout[Slot.FLOOR]})), {})
    bindings = {"old/card": Slot.POSTER_1}
    layout = change(room.layout, Slot.POSTER_1, "old/card", bindings)
    with pytest.raises(EditError, match="duplicate"):
        change(layout, Slot.POSTER_2, "old/card", bindings)


def test_save_is_owner_only_and_requires_current_revision():
    room = Room.initial(12)
    ownership = {"old/card": Slot.POSTER_1}
    draft = change(room.layout, Slot.POSTER_2, "old/card", ownership)
    assert Slot.POSTER_2 not in room.layout
    with pytest.raises(EditError, match="owner"):
        validate_save(room, 13, 0, draft, ownership)
    with pytest.raises(EditError, match="stale"):
        validate_save(room, 12, 1, draft, ownership)
    with pytest.raises(EditError, match="unowned"):
        validate_save(room, 12, 0, draft, {})
    assert validate_save(room, 12, 0, draft, ownership)
    assert not validate_save(room, 12, 0, room.layout, {})
    assert reset() == DEFAULT_LAYOUT
    assert ownership == {"old/card": Slot.POSTER_1}
