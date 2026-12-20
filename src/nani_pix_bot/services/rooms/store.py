"""Room state and ownership through the core progress API."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import ItemSource, SeasonStatus
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.seasons import registry
from nani_pix_bot.services import i18n, ny27_cabinet
from nani_pix_bot.services.achievements import engine
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.ny27_social import art, display
from nani_pix_bot.services.ny27_social.state import item_id as social_item_id
from nani_pix_bot.services.rooms.catalogue import FURNITURE, RUN_ID, Slot
from nani_pix_bot.services.rooms.clubroom import ParticipantPet
from nani_pix_bot.services.rooms.layout import (
    DEFAULT_LAYOUT,
    STARTER_ITEMS,
    EditError,
    Room,
    validate_save,
)
from nani_pix_bot.services.rooms.render import PetArt

ROOM_KIND = "room"
LAYOUT_KEY = "personal"


class ProgressRow(Protocol):
    """Data field of a core player progress record."""

    @property
    def data(self) -> dict[str, Any]:
        """Stored feature data."""
        ...


class ProgressApi(Protocol):
    """Core API used by room transactions."""

    def get_progress(
        self, session: Session, player_id: int, kind: str, key: str
    ) -> ProgressRow | None:
        """Read an existing feature record."""
        ...

    def lock_progress(
        self, session: Session, player_id: int, kind: str, key: str
    ) -> ProgressRow | None:
        """Lock before reading and replacing feature state."""
        ...

    def lock_season(self, session: Session, season_id: int) -> SeasonSchedule | None:
        """Lock a schedule before saving season-scoped objective progress."""
        ...

    def save_progress(
        self, session: Session, player_id: int, kind: str, key: str, data: dict[str, Any]
    ) -> ProgressRow:
        """Replace a feature record within the caller's transaction."""
        ...

    def snapshot(
        self, session: Session, season_id: int, kind: str, key: str, data: dict[str, Any]
    ) -> bool:
        """Write an immutable season snapshot once."""
        ...


@dataclass(frozen=True)
class DisplayItem:
    """An owned historic collectible with its canonical slot and visible art."""

    slot: Slot
    name: str
    asset_key: str


@dataclass(frozen=True)
class RoomView:
    """Saved room, ownership and current visible equipment for one view."""

    room: Room
    items: Mapping[str, DisplayItem]
    pet: PetArt | None

    def bindings(self) -> dict[str, Slot]:
        """Map owned items to the placement slots they are compatible with."""
        return {key: item.slot for key, item in self.items.items()}

    def asset_keys(self) -> dict[str, str]:
        """Resolved display art by permanent item ID."""
        return {key: item.asset_key for key, item in self.items.items()}


def newyear_schedule(session: Session) -> SeasonSchedule | None:
    """The New Year schedule that has started, including archived runs."""
    return session.scalar(
        select(SeasonSchedule)
        .where(SeasonSchedule.run_id == RUN_ID, SeasonSchedule.started_at.is_not(None))
        .order_by(SeasonSchedule.id.desc())
        .limit(1)
    )


def _asset(run_id: str, key: str) -> str:
    return key if run_id == RUN_ID else f"seasons/{run_id}/{key}"


def _display_item(item: registry.ResolvedItem, lang: str) -> DisplayItem | None:
    if furniture := FURNITURE.get(item.item_id):
        return DisplayItem(furniture.slot, item.item.name(lang.upper()), furniture.asset_key)
    group, _, subtype = item.item.key.partition(".")
    if group == "room_furniture":
        group = subtype.split(".", maxsplit=1)[0]
    slot = _DISPLAY_SLOTS.get(group)
    if slot is None:
        return None
    return DisplayItem(slot, item.item.name(lang.upper()), _asset(item.run.run_id, item.item.look))


_DISPLAY_SLOTS = {
    "album_card": Slot.POSTER_1,
    "poster": Slot.POSTER_1,
    "portrait": Slot.PORTRAIT,
    "signed_portrait": Slot.PORTRAIT,
    "trophy": Slot.TROPHY_1,
    Slot.DECORATION.value: Slot.DECORATION,
    Slot.SEASONAL_PROP.value: Slot.SEASONAL_PROP,
}


def grant_room_item(
    session: Session, player_id: int, item_id: str, season_id: int | None = None
) -> bool:
    """Ensure ownership of a registered room collectible."""
    if registry.item(item_id) is None:
        logger.warning("room collectible {item_id!r} is not registered", item_id=item_id)
        return False
    inventory.grant(session, player_id, inventory.ItemGrant(item_id, ItemSource.STORY, season_id))
    return True


def _room(session: Session, owner: int, row: ProgressRow | None) -> Room:
    if row is None:
        cabinet = ny27_cabinet.legacy_room_slots(session, owner)
        return Room(owner, 0, DEFAULT_LAYOUT | cabinet) if cabinet else Room.initial(owner)
    data = row.data
    placements = {Slot(key): item for key, item in data["placements"].items()}
    return Room(owner, data["revision"], placements)


def _starter_items(row: ProgressRow | None) -> frozenset[str]:
    return frozenset(row.data.get("starter_items", ())) if row is not None else frozenset()


def _owned(session: Session, owner: int, lang: str) -> dict[str, DisplayItem]:
    registered = {
        item.item_id: display
        for item in inventory.owned(session, owner)
        if (display := _display_item(item, lang)) is not None
    }
    return {
        **{
            f"{trophy.run_id}/trophy.{trophy.key}": DisplayItem(
                Slot.TROPHY_1,
                i18n.t(f"trophies.name.{trophy.key}", lang),
                _asset(trophy.run_id, f"trophies/{trophy.key}.png"),
            )
            for trophy in ny27_cabinet.cabinet(session, owner)
        },
        **registered,
    }


class RoomStore:
    """Permanent layouts and the currently visible pet."""

    def __init__(
        self,
        progress: ProgressApi,
        reward_move_in: Callable[[Session, SeasonSchedule, int], None] | None = None,
    ) -> None:
        self.progress = progress
        self.reward_move_in = reward_move_in

    def participant_pet(self, session: Session, player_id: int) -> ParticipantPet | None:
        """Resolve the currently equipped, visible companion and accessory."""
        state = self.progress.get_progress(session, player_id, "equipment", "companion")
        if state is None or (look := display.from_equipment(state.data)) is None:
            return None
        body, accessory = art.asset_keys(look)
        return ParticipantPet(player_id, social_item_id("companion", look.key), body, accessory)

    def view(
        self, session: Session, owner_id: int, lang: str, *, initialize: bool = False
    ) -> RoomView:
        """Open a room. Only its owner initializes layout and starter ownership."""
        read = self.progress.lock_progress if initialize else self.progress.get_progress
        row = read(session, owner_id, ROOM_KIND, LAYOUT_KEY)
        room = _room(session, owner_id, row)
        if initialize and (starters := _starter_items(row)) != STARTER_ITEMS:
            added = {
                item_id
                for item_id in sorted(STARTER_ITEMS - starters)
                if grant_room_item(session, owner_id, item_id)
            }
            self._write(session, room, starters | added)
        companion = self.participant_pet(session, owner_id)
        pet = PetArt(companion.asset_key, companion.accessory_key) if companion else None
        return RoomView(room, _owned(session, owner_id, lang), pet)

    def save(
        self, session: Session, actor_id: int, expected: Room, placements: Mapping[Slot, str]
    ) -> bool:
        """Lock and validate before replacing the entire layout at its next revision."""
        if expected.owner_id != actor_id:
            raise EditError("owner")
        season = newyear_schedule(session)
        if season is not None and season.status == SeasonStatus.ACTIVE:
            season = self.progress.lock_season(session, season.id)
        row = self.progress.lock_progress(session, expected.owner_id, ROOM_KIND, LAYOUT_KEY)
        current = _room(session, expected.owner_id, row)
        bindings = {
            key: value.slot for key, value in _owned(session, current.owner_id, "en").items()
        }
        if not validate_save(current, actor_id, expected.revision, placements, bindings):
            return False
        revised = Room(current.owner_id, current.revision + 1, placements)
        with engine.digest(session, None):
            self._write(session, revised, _starter_items(row))
            self._mark_move_in(session, season, actor_id)
        return True

    def _write(self, session: Session, room: Room, starters: frozenset[str]) -> None:
        self.progress.save_progress(
            session,
            room.owner_id,
            ROOM_KIND,
            LAYOUT_KEY,
            {
                "revision": room.revision,
                "placements": {slot.value: key for slot, key in room.layout.items()},
                "starter_items": sorted(starters),
            },
        )

    def _mark_move_in(self, session: Session, season: SeasonSchedule | None, actor_id: int) -> None:
        if season is not None and season.status == SeasonStatus.ACTIVE:
            key = f"{season.id}/room_saves"
            if self.progress.get_progress(session, actor_id, "objectives", key) is None:
                self.progress.save_progress(session, actor_id, "objectives", key, {"count": 1})
                if self.reward_move_in is not None:
                    self.reward_move_in(session, season, actor_id)
