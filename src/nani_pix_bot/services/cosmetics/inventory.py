"""Who owns and has equipped which season cosmetic (seasons spec §3)."""

from dataclasses import dataclass

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import EquippedItem, OwnedItem
from nani_pix_bot.models.enums import CosmeticSlot, EventType, ItemSource
from nani_pix_bot.models.player import Player
from nani_pix_bot.seasons import registry
from nani_pix_bot.seasons.registry import ResolvedItem
from nani_pix_bot.services import events, players
from nani_pix_bot.services.cosmetics import looks


@dataclass(frozen=True)
class ItemGrant:
    item_id: str
    source: ItemSource
    season_id: int | None = None


class EquipRefusedError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def owns(session: Session, player_id: int, item_id: str, *, for_update: bool = False) -> bool:
    stmt = (
        select(OwnedItem.id)
        .where(OwnedItem.player_id == player_id, OwnedItem.item_id == item_id)
        .limit(1)
    )
    return session.scalar(stmt.with_for_update() if for_update else stmt) is not None


def _insert_grant(session: Session, player_id: int, request: ItemGrant) -> bool:
    session.get(Player, player_id, with_for_update=True)
    if owns(session, player_id, request.item_id, for_update=True):
        return False
    session.add(
        OwnedItem(
            player_id=player_id,
            item_id=request.item_id,
            source=request.source,
            season_id=request.season_id,
        )
    )
    session.flush()
    return True


def grant(session: Session, player_id: int, request: ItemGrant) -> bool:
    item_id = request.item_id
    resolved = registry.item(item_id)
    if resolved is None:
        msg = f"unknown item {item_id!r}"
        raise ValueError(msg)
    if request.source not in resolved.item.grant_sources:
        raise ValueError(f"item {item_id!r} cannot be granted from {request.source.value!r}")
    recipient = players.describe_player_id(session, player_id)
    if not _insert_grant(session, player_id, request):
        logger.info(
            "{recipient} already owns {item_id}",
            recipient=recipient,
            recipient_id=player_id,
            item_id=item_id,
        )
        return False
    logger.info(
        "granted {item_id} to {recipient} ({source})",
        item_id=item_id,
        recipient=recipient,
        recipient_id=player_id,
        source=request.source.value,
        season_id=request.season_id,
    )
    events.emit(
        session,
        EventType.ITEM_GAINED,
        events.Involved(actor_id=player_id),
        item_id=item_id,
        source=request.source.value,
        season_id=request.season_id,
    )
    return True


def owned_rows(
    session: Session, player_id: int, slot: CosmeticSlot | None = None
) -> list[tuple[int, ResolvedItem]]:
    """(OwnedItem.id, item) of everything the player owns, in acquisition order.
    The row id is what /cosmetics buttons carry: an item id may not fit a callback."""
    rows = session.execute(
        select(OwnedItem.id, OwnedItem.item_id)
        .where(OwnedItem.player_id == player_id)
        .order_by(OwnedItem.acquired_at, OwnedItem.id)
    )
    found = [(row_id, registry.item(item_id)) for row_id, item_id in rows]
    return [
        (row_id, r)
        for row_id, r in found
        if r is not None and (slot is None or r.item.slot is slot)
    ]


def owned(session: Session, player_id: int, slot: CosmeticSlot | None = None) -> list[ResolvedItem]:
    return [r for _, r in owned_rows(session, player_id, slot)]


def owned_by(session: Session, player_id: int, owned_id: int) -> ResolvedItem | None:
    """The item of OwnedItem row `owned_id`, only when that row is `player_id`'s —
    a forged button carrying someone else's row id gets None."""
    row = session.get(OwnedItem, owned_id)
    if row is None or row.player_id != player_id:
        return None
    return registry.item(row.item_id)


def equip(session: Session, player_id: int, item_id: str) -> ResolvedItem:
    resolved = registry.item(item_id)
    if resolved is None:
        raise EquipRefusedError("unknown")
    if not owns(session, player_id, item_id):
        raise EquipRefusedError("not_owned")
    row = session.get(EquippedItem, (player_id, resolved.item.slot))
    if row is None:
        session.add(EquippedItem(player_id=player_id, slot=resolved.item.slot, item_id=item_id))
    else:
        row.item_id = item_id
    session.flush()
    logger.info("equipped {item_id} as {slot}", item_id=item_id, slot=resolved.item.slot.value)
    return resolved


def unequip(session: Session, player_id: int, slot: CosmeticSlot) -> None:
    row = session.get(EquippedItem, (player_id, slot))
    if row is not None:
        session.delete(row)
        session.flush()
        logger.info("unequipped {slot}", slot=slot.value, item_id=row.item_id)


def equipped(session: Session, player_id: int, slot: CosmeticSlot) -> ResolvedItem | None:
    row = session.get(EquippedItem, (player_id, slot))
    if row is None:
        return None
    resolved = registry.item(row.item_id)
    if resolved is None or looks.problems(resolved):
        logger.warning(
            "equipped {item_id} no longer resolves — ignoring it",
            item_id=row.item_id,
            player_id=player_id,
            slot=slot.value,
        )
        return None
    return resolved


def look(session: Session, player_id: int, slot: CosmeticSlot) -> str | None:
    resolved = equipped(session, player_id, slot)
    return None if resolved is None else resolved.item.look
