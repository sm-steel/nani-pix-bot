"""Permanent ending card ownership by New Year schedule."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.cosmetics import OwnedItem
from nani_pix_bot.services.seasons.ending_album import CARDS
from nani_pix_bot.services.seasons.story_content import RUN_ID


def card_id(number: int) -> str:
    """Resolve the permanent inventory key for an album card."""
    return f"{RUN_ID}/{CARDS[number - 1].item_key}"


_CARD_IDS = {card_id(card.number): card.number for card in CARDS}


def holdings(
    session: Session, season_id: int, players: tuple[int, ...], *, lock: bool = False
) -> dict[int, set[int]]:
    """Read the selected schedule's cards for each player, optionally locking rows."""
    owned: dict[int, set[int]] = {player_id: set() for player_id in players}
    if not owned:
        return owned
    statement = select(OwnedItem.player_id, OwnedItem.item_id).where(
        OwnedItem.season_id == season_id,
        OwnedItem.player_id.in_(players),
        OwnedItem.item_id.in_(_CARD_IDS.keys()),
    )
    for player_id, item_id in session.execute(statement.with_for_update() if lock else statement):
        owned[player_id].add(_CARD_IDS[item_id])
    return owned


def owned_cards(session: Session, season_id: int, player_id: int) -> frozenset[int]:
    """Read one player's gallery for the selected schedule."""
    return frozenset(holdings(session, season_id, (player_id,))[player_id])
