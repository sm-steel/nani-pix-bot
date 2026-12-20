"""Permanent trophy provenance and ownership-checked display slots."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.models.player import Player
from nani_pix_bot.models.season import SeasonSchedule
from nani_pix_bot.models.season_progress import PlayerProgress
from nani_pix_bot.seasons import registry
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.events import as_utc
from nani_pix_bot.services.ny27_gifts import RUN_ID
from nani_pix_bot.services.ny27_trophies import (
    BOND_TROPHIES,
    BOND_TROPHY_THRESHOLD,
    TROPHY_KEYS,
    TrophyProgress,
    cabinet_awards,
)
from nani_pix_bot.services.rooms.catalogue import Slot
from nani_pix_bot.services.seasons import progress

__all__ = ["TrophySlot", "award_bond", "award_progress", "cabinet", "displayed", "set_display"]

_TROPHY = "trophy"
_ITEM_KEYS = {f"{RUN_ID}/trophy.{key}": key for key in TROPHY_KEYS}


class TrophySlot(StrEnum):
    """The three places a player can display owned trophies."""

    PROFILE = "trophy_profile"
    ROOM_LEFT = "trophy_room_left"
    ROOM_RIGHT = "trophy_room_right"


ROOM_SLOTS = {TrophySlot.ROOM_LEFT: Slot.TROPHY_1, TrophySlot.ROOM_RIGHT: Slot.TROPHY_2}


@dataclass(frozen=True)
class DisplayChoice:
    """Set a trophy or clear a specific displayed trophy."""

    slot: TrophySlot
    key: str | None
    expected: str | None = None


@dataclass(frozen=True)
class BondMilestone:
    """Companion progress that can qualify for a bond trophy."""

    companion_key: str
    participations: int
    at: datetime


@dataclass(frozen=True)
class TrophyAward:
    """The provenance of one trophy entitlement."""

    key: str
    source: str
    at: datetime


@dataclass(frozen=True)
class Trophy:
    """Original provenance of a permanent cabinet entry."""

    key: str
    player_id: int
    season_id: int | None
    run_id: str
    source: str
    awarded_at: datetime


def cabinet(session: Session, player_id: int) -> list[Trophy]:
    """Return all owned trophies in original award order."""
    rows = session.scalars(
        select(PlayerProgress)
        .where(
            PlayerProgress.player_id == player_id,
            PlayerProgress.kind == _TROPHY,
        )
        .order_by(PlayerProgress.updated_at, PlayerProgress.key)
    )
    trophies = {
        row.key: Trophy(
            row.key,
            player_id,
            row.data["season_id"],
            row.data["run_id"],
            row.data["source"],
            as_utc(datetime.fromisoformat(row.data["awarded_at"])),
        )
        for row in rows
    }
    items = session.scalars(
        select(OwnedItem).where(OwnedItem.player_id == player_id, OwnedItem.item_id.in_(_ITEM_KEYS))
    )
    for row in items:
        key = _ITEM_KEYS[row.item_id]
        trophy = Trophy(
            key, player_id, row.season_id, RUN_ID, str(row.source), as_utc(row.acquired_at)
        )
        previous = trophies.get(key)
        if previous is None or trophy.awarded_at < previous.awarded_at:
            trophies[key] = trophy
    return sorted(trophies.values(), key=lambda trophy: (trophy.awarded_at, trophy.key))


def _owns(session: Session, player_id: int, key: str, *, lock: bool = False) -> bool:
    read = progress.lock_progress if lock else progress.get_progress
    item_id = f"{RUN_ID}/trophy.{key}"
    return read(session, player_id, _TROPHY, key) is not None or (
        item_id in _ITEM_KEYS and inventory.owns(session, player_id, item_id, for_update=lock)
    )


def grant(
    session: Session,
    season: SeasonSchedule,
    player_id: int,
    award: TrophyAward,
) -> bool:
    """Preserve the first valid grant for this player and stable trophy key."""
    key = award.key
    if season.run_id != RUN_ID or key not in TROPHY_KEYS:
        return False
    player = session.get(Player, player_id, with_for_update=True)
    if player is None or _owns(session, player_id, key, lock=True):
        return False
    progress.save_progress(
        session,
        player_id,
        _TROPHY,
        key,
        {
            "season_id": season.id,
            "run_id": season.run_id,
            "source": award.source,
            "awarded_at": as_utc(award.at).isoformat(),
        },
    )
    item_id = f"{RUN_ID}/trophy.{key}"
    if registry.item(item_id) is not None:
        request = inventory.ItemGrant(item_id, ItemSource.TROPHY, season.id)
        inventory.grant(session, player_id, request)
    logger.info(
        "awarded trophy {trophy} to {recipient_id}",
        trophy=key,
        recipient_id=player_id,
        season_id=season.id,
        source=award.source,
    )
    return True


def award_progress(
    session: Session,
    season: SeasonSchedule,
    player_id: int,
    stats: TrophyProgress,
    now: datetime,
) -> None:
    """Grant earned trophies after a qualifying game or a collection update."""
    for key in cabinet_awards(stats):
        grant(session, season, player_id, TrophyAward(key, "progress", now))


def award_bond(
    session: Session,
    origin: SeasonSchedule,
    player_id: int,
    bond: BondMilestone,
) -> bool:
    """Grant the pet's permanent bond trophy, including future seasons."""
    key = BOND_TROPHIES.get(bond.companion_key)
    if key is None or bond.participations < BOND_TROPHY_THRESHOLD:
        return False
    award = TrophyAward(key, f"bond:{bond.companion_key}", bond.at)
    return grant(session, origin, player_id, award)


def displayed(session: Session, player_id: int, slot: TrophySlot) -> str | None:
    """Resolve the current display key against the owner's cabinet."""
    if slot in ROOM_SLOTS:
        from nani_pix_bot.services.rooms.trophy_display import shown

        return shown(session, player_id, ROOM_SLOTS[slot])
    return _equipment_trophy(session, player_id, slot)


def _equipment_trophy(session: Session, player_id: int, slot: TrophySlot) -> str | None:
    row = progress.get_progress(session, player_id, "equipment", slot.value)
    if row is None:
        return None
    key = row.data.get("item_id")
    if isinstance(key, str) and _owns(session, player_id, key):
        return key
    return None


def legacy_room_slots(session: Session, player_id: int) -> dict[Slot, str]:
    """Resolve owned trophies saved before display moved into the room layout."""
    return {
        placement: f"{RUN_ID}/trophy.{key}"
        for equipment, placement in ROOM_SLOTS.items()
        if (key := _equipment_trophy(session, player_id, equipment)) is not None
    }


def set_display(
    session: Session,
    actor_id: int,
    owner_id: int,
    choice: DisplayChoice,
) -> bool:
    """Set or clear a display as its owner, using an owned trophy key."""
    if choice.slot in ROOM_SLOTS:
        from nani_pix_bot.services.rooms.trophy_display import place

        return actor_id == owner_id and place(session, owner_id, choice)
    if actor_id != owner_id or session.get(Player, owner_id, with_for_update=True) is None:
        return False
    if choice.key is not None and not _owns(session, owner_id, choice.key, lock=True):
        return False
    if choice.expected is not None:
        current = progress.lock_progress(session, owner_id, "equipment", choice.slot.value)
        if current is None or current.data.get("item_id") != choice.expected:
            return False
    progress.save_progress(
        session,
        owner_id,
        "equipment",
        choice.slot.value,
        {"item_id": choice.key},
    )
    logger.info("set trophy display {slot} to {trophy}", slot=choice.slot.value, trophy=choice.key)
    return True
