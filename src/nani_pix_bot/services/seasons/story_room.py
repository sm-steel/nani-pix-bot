"""Place an owned ending card through the room editor's validation."""

from importlib import import_module
from types import SimpleNamespace

from sqlalchemy.orm import Session

from nani_pix_bot.services.seasons import story_store


def _room_progress():
    core = import_module("nani_pix_bot.services.seasons.progress")

    def get_progress(session: Session, player: int, kind: str, key: str, for_update: bool = False):
        read = core.lock_progress if for_update else core.get_progress
        return read(session, player, kind, key)

    return SimpleNamespace(
        get_progress=get_progress,
        lock_season=core.lock_season,
        save_progress=core.save_progress,
        snapshot=core.snapshot,
    )


def _room_store():
    try:
        store = import_module("nani_pix_bot.services.rooms.store")
    except ModuleNotFoundError as error:
        if error.name not in ("nani_pix_bot.services.rooms", "nani_pix_bot.services.rooms.store"):
            raise
        return None
    return store.RoomStore(_room_progress())


def display_card(session: Session, season_id: int, owner: int, actor: int, number: int) -> bool:
    """Display a card in the owner's next free poster slot, or replace the first."""
    if actor != owner or number not in story_store.owned_cards(session, season_id, owner):
        return False
    room_store = _room_store()
    if room_store is None or room_store.progress.lock_season(session, season_id) is None:
        return False
    layout = import_module("nani_pix_bot.services.rooms.layout")
    view = room_store.view(session, owner, "en", initialize=True)
    item_id = story_store.card_id(number)
    if item_id in view.room.layout.values():
        return True
    slot = next(
        (slot for slot in ("poster_1", "poster_2") if slot not in view.room.layout), "poster_1"
    )
    bindings = view.bindings()
    if item_id not in bindings:
        return False
    draft = layout.change(view.room.layout, slot, item_id, bindings)
    return bool(room_store.save(session, actor, view.room, draft))
