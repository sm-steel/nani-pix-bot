"""Use the room revision for display changes made from the trophy cabinet."""

from sqlalchemy.orm import Session

from nani_pix_bot.models.player import Player
from nani_pix_bot.services.ny27_cabinet import ROOM_SLOTS, DisplayChoice
from nani_pix_bot.services.rooms.catalogue import RUN_ID, Slot
from nani_pix_bot.services.rooms.integration import ROOMS
from nani_pix_bot.services.rooms.layout import EditError, change

_PREFIX = f"{RUN_ID}/trophy."


def _key(item: str | None) -> str | None:
    return item.removeprefix(_PREFIX) if item is not None and item.startswith(_PREFIX) else None


def shown(session: Session, owner_id: int, slot: Slot) -> str | None:
    """Return the cabinet key for the trophy in the saved room."""
    view = ROOMS.view(session, owner_id, "EN")
    item = view.room.layout.get(slot)
    return _key(item) if item in view.items else None


def place(session: Session, owner_id: int, choice: DisplayChoice) -> bool:
    """Validate a cabinet choice and save both display positions in the room revision."""
    if session.get(Player, owner_id) is None:
        return False
    view = ROOMS.view(session, owner_id, "EN")
    slot = ROOM_SLOTS[choice.slot]
    if choice.expected is not None and choice.expected != _key(view.room.layout.get(slot)):
        return False
    item = f"{_PREFIX}{choice.key}" if choice.key is not None else None
    try:
        draft = change(view.room.layout, slot, item, view.bindings())
        ROOMS.save(session, owner_id, view.room, draft)
    except EditError:
        return False
    return True
