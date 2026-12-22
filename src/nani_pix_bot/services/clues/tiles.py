"""The tile chosen for a round and the grid in use when it was purchased."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.clue_purchase import CluePurchase
from nani_pix_bot.models.enums import ClueKind

TILE_GRID = (3, 2)
TILE_COUNT = TILE_GRID[0] * TILE_GRID[1]
LEGACY_GRID = (8, 8)


def _first_tile(session: Session, game_id: int) -> CluePurchase | None:
    return session.scalar(
        select(CluePurchase)
        .where(CluePurchase.game_id == game_id, CluePurchase.kind == ClueKind.TILE)
        .order_by(CluePurchase.id)
        .limit(1)
    )


def round_tile(session: Session, game_id: int) -> int | None:
    """Every buyer gets the first tile still held in this round."""
    first = _first_tile(session, game_id)
    return first.tile_index if first else None


def round_grid(session: Session, game_id: int) -> tuple[int, int]:
    """Keep the original grid in rounds with a pre-upgrade purchase."""
    first = _first_tile(session, game_id)
    return LEGACY_GRID if first and first.reveal is None else TILE_GRID


def valid_choice(session: Session, game_id: int, index: int | None) -> bool:
    """Only the first buyer may pick a new region."""
    chosen = round_tile(session, game_id)
    if chosen is not None:
        return index == chosen
    return isinstance(index, int) and 0 <= index < TILE_COUNT
