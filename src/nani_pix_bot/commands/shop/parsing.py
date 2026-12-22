"""Parse clue selection and payment callbacks."""

from dataclasses import dataclass

from nani_pix_bot.commands.shop.keyboards import SHOP_PAY_PREFIX, SHOP_TILE_PREFIX
from nani_pix_bot.models.enums import ClueKind
from nani_pix_bot.services.clues.shop import MAX_EXTRA_SCREENSHOTS
from nani_pix_bot.services.clues.tiles import LEGACY_GRID, TILE_COUNT


@dataclass(frozen=True)
class Selection:
    """A quoted clue and any screenshot count or tile index tied to it."""

    game_id: int
    kind: ClueKind
    price: int | None
    index: int | None = None
    use_ticket: bool = False
    choose_payment: bool = False


def _price(method: str, *, confirm: bool = False) -> int:
    if not method.startswith("p" if confirm else ("p", "q")):
        raise ValueError("payment method is invalid")
    price = int(method[1:])
    if price < 0:
        raise ValueError("price is negative")
    return price


def _index(kind: ClueKind, value: str) -> int:
    limit = MAX_EXTRA_SCREENSHOTS
    if kind is ClueKind.TILE:
        if not value.startswith("r"):
            raise ValueError("tile button uses an obsolete grid")
        value = value[1:]
        limit = LEGACY_GRID[0] * LEGACY_GRID[1]
    index = int(value)
    if not 0 <= index < limit:
        raise ValueError("clue index is out of range")
    return index


def parse_selection(data: str) -> Selection | None:
    """Read a buy, tile, or payment callback, including unquoted old menus."""
    _, _, *parts = data.split(":")
    try:
        if data.startswith(SHOP_TILE_PREFIX):
            return _parse_tile(parts)
        return _parse_offer(parts, confirm=data.startswith(SHOP_PAY_PREFIX))
    except ValueError:
        return None


def _parse_tile(parts: list[str]) -> Selection | None:
    if len(parts) not in (2, 3):
        return None
    game, cell, *quote = parts
    price = _price(quote[0]) if quote else None
    index = _index(ClueKind.TILE, cell)
    if index >= TILE_COUNT:
        return None
    return Selection(
        int(game),
        ClueKind.TILE,
        price,
        index,
        choose_payment=bool(quote and quote[0].startswith("q")),
    )


def _parse_offer(parts: list[str], *, confirm: bool) -> Selection | None:
    if len(parts) < 2:
        return None
    game, kind_value, *payment = parts
    kind = ClueKind(kind_value)
    needs_index = kind is ClueKind.SCREENSHOT or (confirm and kind is ClueKind.TILE)
    expected_parts = 1 + needs_index
    if len(payment) == expected_parts - 1 and not confirm:
        index = _index(kind, payment[0]) if needs_index else None
        return Selection(int(game), kind, None, index)
    if len(payment) != expected_parts:
        return None
    method, *suffix = payment
    use_ticket = confirm and method == "t"
    price = None if use_ticket else _price(method, confirm=confirm)
    index = _index(kind, suffix[0]) if needs_index else None
    return Selection(int(game), kind, price, index, use_ticket, method.startswith("q"))
