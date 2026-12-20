"""Place an owned ending card through the room editor's validation."""

from sqlalchemy.orm import Session

from nani_pix_bot.services.rooms.catalogue import Slot
from nani_pix_bot.services.rooms.integration import ROOMS
from nani_pix_bot.services.rooms.layout import change
from nani_pix_bot.services.seasons import progress, story_store


def display_card(session: Session, season_id: int, owner: int, actor: int, number: int) -> bool:
    """Display a card in the owner's next free poster slot, or replace the first."""
    if actor != owner or number not in story_store.owned_cards(session, season_id, owner):
        return False
    if progress.lock_season(session, season_id) is None:
        return False
    view = ROOMS.view(session, owner, "en", initialize=True)
    item_id = story_store.card_id(number)
    if item_id in view.room.layout.values():
        return True
    slot = next(
        (slot for slot in (Slot.POSTER_1, Slot.POSTER_2) if slot not in view.room.layout),
        Slot.POSTER_1,
    )
    bindings = view.bindings()
    if item_id not in bindings:
        return False
    draft = change(view.room.layout, slot, item_id, bindings)
    return ROOMS.save(session, actor, view.room, draft)
