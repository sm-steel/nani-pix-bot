"""Persistence keys and provenance shared by social feature services."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.enums import ItemSource
from nani_pix_bot.models.player import Player
from nani_pix_bot.services.cosmetics import inventory
from nani_pix_bot.services.ny27_social.catalogue import RUN_ID
from nani_pix_bot.services.seasons.progress import get_progress, lock_progress, save_progress


@dataclass(frozen=True)
class Origin:
    """The game and season that first qualified for a reward."""

    season_id: int | None
    game_id: int | None = None


def lock_player(session: Session, player_id: int) -> None:
    """Serialize writes to a player's social state."""
    session.execute(
        select(Player.telegram_user_id)
        .where(Player.telegram_user_id == player_id)
        .with_for_update()
    ).scalar_one()


def read(
    session: Session, player_id: int, kind: str, key: str, for_update: bool = False
) -> dict[str, Any]:
    """Read a permanent social-state payload."""
    resolve = lock_progress if for_update else get_progress
    row = resolve(session, player_id, kind, key)
    return row.data if row is not None else {}


def store(session: Session, player_id: int, kind: str, key: str, data: dict[str, Any]) -> None:
    """Replace a permanent social-state payload."""
    save_progress(session, player_id, kind, key, data)


def item_id(slot: str, key: str) -> str:
    """Return a full permanent item ID."""
    return f"{RUN_ID}/{slot}.{key}"


def grant(
    session: Session, player_id: int, origin: Origin, items: list[str], source: ItemSource
) -> tuple[str, ...]:
    """Grant distinct permanent items and record the originating game."""
    added = []
    for key in items:
        if inventory.owns(session, player_id, key, for_update=True):
            continue
        if inventory.grant(session, player_id, inventory.ItemGrant(key, source, origin.season_id)):
            store(session, player_id, "social_reward", key, {"game_id": origin.game_id})
            added.append(key)
    return tuple(added)
