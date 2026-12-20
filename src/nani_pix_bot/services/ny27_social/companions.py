"""Companion unlocks, activation equipment and evergreen bond rewards."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.services.achievements import newyear_social
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.ny27_social import state
from nani_pix_bot.services.ny27_social.catalogue import (
    BOND,
    BOND_ACCESSORIES,
    PETS,
    RUN_ID,
    SHOP_ACCESSORIES,
    UNIVERSAL_ACCESSORIES,
    UNLOCKS,
    level,
)
from nani_pix_bot.services.ny27_social.state import Origin, item_id
from nani_pix_bot.services.seasons import progress


@dataclass(frozen=True)
class Collection:
    """Permanent ownership, progress and current companion settings."""

    owned: set[str]
    unlocks: dict[str, int]
    bonds: dict[str, int]
    active: str | None
    hidden: bool
    accessory: str | None
    special: bool


def equipment(session: Session, player_id: int, *, for_update: bool = False) -> dict[str, Any]:
    """Load the selected companion and display preferences."""
    return state.read(session, player_id, "equipment", "companion", for_update=for_update)


def key_for(full_id: str | None) -> str | None:
    """Read a known pet from an equipment ID or a stored snapshot key."""
    key = (full_id or "").removeprefix(item_id("companion", ""))
    return key if key in PETS else None


def _unlocks(data: dict[str, Any]) -> dict[str, int]:
    return dict(
        zip(
            PETS,
            (
                data.get("played", 0),
                data.get("hosted", 0),
                data.get("glitch_wins", 0),
                len(data.get("twists", ())),
                data.get("completed_sets", 0),
                data.get("cards", 0),
            ),
            strict=True,
        )
    )


def collection(session: Session, player_id: int) -> Collection:
    """Load companion progress even when no season is open."""
    selected = equipment(session, player_id)
    data = state.read(session, player_id, "companion", RUN_ID)
    return Collection(
        {pet for pet in PETS if inventory.owns(session, player_id, item_id("companion", pet))},
        _unlocks(data),
        data.get("bonds", {}),
        key_for(selected.get("item_id")),
        selected.get("hidden", False),
        selected.get("accessory"),
        selected.get("special", False),
    )


def equip(session: Session, player_id: int, pet: str | None) -> bool:
    """Equip one owned pet or clear the current selection."""
    state.lock_player(session, player_id)
    chosen = None if pet is None else item_id("companion", pet)
    if chosen is not None and (pet not in PETS or not inventory.owns(session, player_id, chosen)):
        return False
    selected = equipment(session, player_id, for_update=True)
    if selected.get("item_id") != chosen:
        state.store(
            session,
            player_id,
            "equipment",
            "companion",
            {
                "item_id": chosen,
                "hidden": selected.get("hidden", False),
            },
        )
    return True


def set_hidden(session: Session, player_id: int, hidden: bool) -> None:
    """Set the display preference without affecting bond credit."""
    state.lock_player(session, player_id)
    state.store(
        session,
        player_id,
        "equipment",
        "companion",
        {
            **equipment(session, player_id, for_update=True),
            "hidden": hidden,
        },
    )


def accessories(session: Session, player_id: int, pet: str) -> tuple[str, ...]:
    """Resolve the pet's unlocked personal, shop and universal accessories."""
    if pet not in PETS:
        return ()
    candidates = (BOND_ACCESSORIES[pet], SHOP_ACCESSORIES[pet], *UNIVERSAL_ACCESSORIES)
    return tuple(
        key
        for key in candidates
        if inventory.owns(session, player_id, item_id("pet_accessory", key))
    )


def set_look(session: Session, player_id: int, choice: str, *, special: bool) -> bool:
    """Select an owned accessory or an unlocked special appearance."""
    origin = (
        None
        if special or choice == "off"
        else newyear_social.accessory_origin(session, player_id, item_id("pet_accessory", choice))
    )
    state.lock_player(session, player_id)
    selected = equipment(session, player_id, for_update=True)
    pet = key_for(selected.get("item_id"))
    if pet is None:
        return False
    if special:
        if choice not in ("on", "off"):
            return False
        if choice == "on" and not inventory.owns(session, player_id, item_id("pet_look", pet)):
            return False
        change = {"special": choice == "on"}
    else:
        if choice != "off" and choice not in accessories(session, player_id, pet):
            return False
        change = {"accessory": None if choice == "off" else choice}
    state.store(session, player_id, "equipment", "companion", {**selected, **change})
    if origin is not None and selected.get("accessory") != choice:
        newyear_social.record_equipment(session, player_id, origin)
    return True


def _unlock_rewards(
    session: Session, player_id: int, origin: Origin, data: dict[str, Any]
) -> tuple[str, ...]:
    progress = _unlocks(data)
    items = [
        item_id("companion", key)
        for key, threshold in UNLOCKS.items()
        if progress[key] >= threshold
    ]
    granted = state.grant(session, player_id, origin, items, ItemSource.STORY)
    if granted and origin.season_id is not None:
        newyear_social.record_bond(
            session, origin.season_id, origin.game_id, player_id, data.get("bonds", {})
        )
    return granted


def _bond_rewards(points: int, pet: str) -> list[str]:
    earned = level(points, BOND) - 1
    keys = [
        item_id("pet_interaction", pet),
        item_id("pet_accessory", BOND_ACCESSORIES[pet]),
        item_id("pet_look", pet),
        item_id("portrait", f"bond_{pet}"),
    ]
    return keys[:earned] + ([item_id("trophy", f"bond_{pet}")] if earned == len(keys) else [])


def advance(
    session: Session,
    player_id: int,
    origin: Origin,
    pet: str | None,
    season_delta: dict[str, Any],
) -> tuple[str, ...]:
    """Apply one participation's new counters while the caller holds the player lock."""
    data = state.read(session, player_id, "companion", RUN_ID, for_update=True)
    updated = {**data, **season_delta}
    if pet is not None:
        bonds = data.get("bonds", {})
        updated["bonds"] = {**bonds, pet: bonds.get(pet, 0) + 1}
    if updated != data:
        state.store(session, player_id, "companion", RUN_ID, updated)
    granted = _unlock_rewards(session, player_id, origin, updated) if season_delta else ()
    if pet is not None:
        items = _bond_rewards(updated["bonds"][pet], pet)
        granted += state.grant(session, player_id, origin, items, ItemSource.BOND)
        if season_delta and origin.season_id is not None:
            newyear_social.record_bond(
                session, origin.season_id, origin.game_id, player_id, updated["bonds"]
            )
    return granted


def sync_album(
    session: Session, player_id: int, origin: Origin, cards: int, completed_sets: int
) -> tuple[str, ...]:
    """Supply current New Year album totals after granting shared or personal cards."""
    if not 0 <= cards <= 36 or not 0 <= completed_sets <= cards // 6:
        raise ValueError("album totals are outside the new year catalogue")
    if origin.season_id is not None:
        progress.lock_season(session, origin.season_id)
    state.lock_player(session, player_id)
    data = state.read(session, player_id, "companion", RUN_ID, for_update=True)
    updated = {
        **data,
        "cards": max(data.get("cards", 0), cards),
        "completed_sets": max(data.get("completed_sets", 0), completed_sets),
    }
    state.store(session, player_id, "companion", RUN_ID, updated)
    return _unlock_rewards(session, player_id, origin, updated)
