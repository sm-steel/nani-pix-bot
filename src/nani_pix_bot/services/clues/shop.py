"""Clue-shop rules: what a player may buy in the active game, at what
price, and the purchase/refund bookkeeping. Charges go through the
currency wallet (player -> house); purchase state is a CluePurchase row.
Network and Telegram work (fetching screenshots, sending clues) stays in
commands/shop/ — this module only decides and records."""

import enum
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import blake2s

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from nani_pix_bot.models.clue_purchase import CluePurchase
from nani_pix_bot.models.enums import (
    SHOP_CLUES,
    ClueKind,
    ClueScreenshotMode,
    ConsumableKind,
    CurrencyReason,
    EventType,
    GameStatus,
    Provider,
)
from nani_pix_bot.models.game import Game
from nani_pix_bot.models.player import Player
from nani_pix_bot.seasons.definition import Modifier
from nani_pix_bot.services import events
from nani_pix_bot.services import game as game_service
from nani_pix_bot.services.clues import author_list, discount, handouts, reveal, token_clues
from nani_pix_bot.services.clues.refunds import (
    RefundableItem as RefundableItem,
)
from nani_pix_bot.services.clues.refunds import (
    refund as refund,
)
from nani_pix_bot.services.clues.refunds import (
    refund_game as refund_game,
)
from nani_pix_bot.services.clues.refunds import (
    refundable_player_ids as refundable_player_ids,
)
from nani_pix_bot.services.clues.refunds import (
    refundable_purchases as refundable_purchases,
)
from nani_pix_bot.services.cosmetics import consumables
from nani_pix_bot.services.economy import config, wallet
from nani_pix_bot.services.economy.config import EconomyKey
from nani_pix_bot.services.seasons import modifiers

MAX_EXTRA_SCREENSHOTS = 3
TILE_GRID = 8
# Providers whose screenshot lists are real in-episode frames. Tenrai is
# deliberately absent: its /pictures endpoint returns promotional art.
CLUE_SCREENSHOT_PROVIDERS: tuple[Provider, ...] = (Provider.SHIKIMORI, Provider.TMDB)
# Which supplies each clue screenshot mode draws from: (the author's list,
# a provider's random frames).
_MODE_SUPPLIES = {
    ClueScreenshotMode.RANDOM: (False, True),
    ClueScreenshotMode.AUTHOR: (True, False),
    ClueScreenshotMode.BOTH: (True, True),
}
# How a screenshot purchase's log line names where it came from.
_SCREENSHOT_ORIGIN = {True: "from the author's list", False: "random pick"}
TEXT_KINDS = frozenset(ClueKind) - {ClueKind.SCREENSHOT, ClueKind.TILE}
_LETTER_KINDS = frozenset({ClueKind.FIRST_LETTER, ClueKind.LAST_LETTER})

_PRICE_KEYS = {
    ClueKind.YEAR: EconomyKey.CLUE_YEAR,
    ClueKind.GENRES: EconomyKey.CLUE_GENRES,
    ClueKind.STUDIO: EconomyKey.CLUE_STUDIO,
    ClueKind.BLUEPRINT: EconomyKey.CLUE_BLUEPRINT,
    ClueKind.RANDOM_LETTER: EconomyKey.CLUE_RANDOM_LETTER,
    ClueKind.TILE: EconomyKey.CLUE_TILE,
}
# Menu order: cheapest text clue first, image clues last.
_MENU_ORDER = (
    ClueKind.YEAR,
    ClueKind.GENRES,
    ClueKind.STUDIO,
    ClueKind.BLUEPRINT,
    ClueKind.RANDOM_LETTER,
    ClueKind.SCREENSHOT,
    ClueKind.TILE,
)


class Refusal(enum.StrEnum):
    NO_GAME = "no_game"  # no ACTIVE game, or a different one than the button's
    SETTER = "setter"
    ALREADY_OWNED = "already_owned"
    UNAVAILABLE = "unavailable"
    INSUFFICIENT = "insufficient"
    NO_TICKET = "no_ticket"
    PRICE_CHANGED = "price_changed"


class ShopRefusedError(Exception):
    def __init__(self, refusal: Refusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


@dataclass(frozen=True)
class Offer:
    kind: ClueKind
    price: int
    affordable: bool
    owned_screenshots: int = 0  # screenshots the buyer holds (SCREENSHOT offer only)
    token: bool = False  # the buyer can choose to spend one ticket


@dataclass(frozen=True)
class PurchaseRequest:
    kind: ClueKind
    tile_index: int | None = None
    screenshot_url: str | None = None
    screenshot_fingerprint: int | None = None  # services/pixelate/fingerprint.py
    screenshot_original: bytes | None = None  # full-quality bytes, kept for the album
    screenshot_from_author: bool = False  # from the author's list, not a random pick
    use_ticket: bool = False
    expected_price: int | None = None
    expected_screenshots: int | None = None
    lang: str = "en"


def owned_kinds(session: Session, game_id: int, player_id: int) -> set[ClueKind]:
    return {ClueKind(p.kind) for p in reveal.purchases(session, game_id, player_id)}


def round_tile(session: Session, game_id: int) -> int | None:
    """The round's one tile: the position the game's first tile buyer
    picked, which every later buyer gets too. None until someone buys."""
    stmt = (
        select(CluePurchase.tile_index)
        .where(CluePurchase.game_id == game_id, CluePurchase.kind == ClueKind.TILE)
        .order_by(CluePurchase.id)
        .limit(1)
    )
    return session.scalars(stmt).first()


def owned_screenshot_urls(session: Session, game_id: int, player_id: int) -> set[str]:
    return {
        p.screenshot_url
        for p in reveal.purchases(session, game_id, player_id)
        if p.kind == ClueKind.SCREENSHOT and p.screenshot_url is not None
    }


def active_game_for(session: Session, game_id: int) -> Game | None:
    """The ACTIVE game, iff its id is `game_id`."""
    game = game_service.active_or_setup_game(session)
    if game is None or game.status != GameStatus.ACTIVE or game.id != game_id:
        return None
    return game


def _screenshot_count(session: Session, game: Game, buyer: Player) -> int:
    return len(owned_screenshot_urls(session, game.id, buyer.telegram_user_id))


@dataclass(frozen=True)
class _Quote:
    """A clue's price and how it was reached: the configured `base`, then
    HARD MODE's and the season's discount percentages."""

    base: int
    hard_mode_pct: int
    season_pct: int
    cost: int

    def log_fields(self) -> dict[str, object]:
        """Purchase-line kwargs: the discount as structured fields plus its
        text as `discount`, empty when neither discount applies."""
        if not (self.hard_mode_pct or self.season_pct):
            return {"discount": ""}
        return {
            "discount": (
                f", discounted from {self.base} 💠 "
                f"(HARD MODE {self.hard_mode_pct}%, season {self.season_pct}%)"
            ),
            "base_price": self.base,
            "hard_mode_pct": self.hard_mode_pct,
            "season_pct": self.season_pct,
        }


def _base_price(session: Session, game: Game, buyer: Player, kind: ClueKind) -> int:
    amounts = config.get_amounts(session)
    if kind is ClueKind.RANDOM_LETTER:
        # A stable roll prevents reopening the menu or restarting the bot to reroll.
        seed = f"letter/{game.id}/{buyer.telegram_user_id}".encode()
        roll = int.from_bytes(blake2s(seed, digest_size=4).digest(), "big") % 51
        return amounts[EconomyKey.CLUE_RANDOM_LETTER] + 50 + roll
    if kind is ClueKind.SCREENSHOT:
        already = _screenshot_count(session, game, buyer)
        return (
            amounts[EconomyKey.CLUE_SCREENSHOT] + amounts[EconomyKey.CLUE_SCREENSHOT_STEP] * already
        )
    if kind not in _PRICE_KEYS:
        raise ShopRefusedError(Refusal.UNAVAILABLE)
    return amounts[_PRICE_KEYS[kind]]


def price(session: Session, game: Game, buyer: Player, kind: ClueKind) -> int:
    return _quote(session, game, _base_price(session, game, buyer, kind)).cost


def _quote(session: Session, game: Game, base: int) -> _Quote:
    """HARD MODE's clue sale (issue #254) and the season's clue discount
    (seasons spec §5), stacked by `discount.apply`."""
    hard_mode = game.hard_mode_clue_discount if game.hard_mode else 0
    season = modifiers.for_game(session, game).get(Modifier.CLUE_DISCOUNT_PCT, 0)
    cost = discount.apply(base, hard_mode, season)
    logger.debug("clue price {base} -> {cost}", base=base, cost=cost, game_id=game.id)
    return _Quote(base=base, hard_mode_pct=hard_mode or 0, season_pct=season, cost=cost)


def clue_screenshot_providers(game: Game) -> list[Provider]:
    """Where the extra-screenshot clue may fetch from, best first: only the
    providers with genuine in-episode frames (CLUE_SCREENSHOT_PROVIDERS) the
    game has an id for, with the provider the round's own screenshot came
    from ahead of the rest. Tenrai is never used here — its pictures are
    promotional art (posters/key visuals) that can show the title."""
    providers = [
        provider
        for provider in CLUE_SCREENSHOT_PROVIDERS
        if getattr(game, provider.id_attr_name) is not None
    ]
    if game.screenshot_source in providers:
        own = Provider(game.screenshot_source)
        providers.remove(own)
        providers.insert(0, own)
    return providers


def screenshot_source_open(
    mode: ClueScreenshotMode, *, unsold_author: int, has_provider: bool
) -> bool:
    """Whether the game's clue screenshot mode still has somewhere to take
    an extra screenshot from (issue #450): Random needs a provider with
    frames (`has_provider`), Author's an unsold entry of the author's list
    (`unsold_author` left), and Both either one."""
    supplies = (unsold_author > 0, has_provider)
    return any(used and left for used, left in zip(_MODE_SUPPLIES[mode], supplies, strict=True))


def _screenshot_source_open(session: Session, game: Game) -> bool:
    return screenshot_source_open(
        ClueScreenshotMode(game.clue_screenshot_mode),
        unsold_author=len(author_list.unsold(session, game)),
        has_provider=bool(clue_screenshot_providers(game)),
    )


def _available(session: Session, game: Game, buyer: Player, kind: ClueKind, lang: str) -> bool:
    if kind in TEXT_KINDS:
        return kind in SHOP_CLUES and reveal.available(session, game, buyer, kind, lang)
    if kind is ClueKind.SCREENSHOT:
        return _screenshot_count(
            session, game, buyer
        ) < MAX_EXTRA_SCREENSHOTS and _screenshot_source_open(session, game)
    # TILE: only a single-original-image game, and once per player.
    return not game.hard_mode and ClueKind.TILE not in owned_kinds(
        session, game.id, buyer.telegram_user_id
    )


def _already_owned(session: Session, game: Game, buyer: Player, request: PurchaseRequest) -> bool:
    once_only = request.kind in TEXT_KINDS or request.kind is ClueKind.TILE
    return (
        once_only
        and purchase_of_kind(session, game.id, buyer.telegram_user_id, request.kind) is not None
    )


def offers(session: Session, game: Game, buyer: Player, lang: str) -> list[Offer]:
    """What the shop menu lists: available, not-yet-owned items. Owned
    text clues and the tile drop out; the screenshot stays while more can
    be bought.
    `lang` picks the title fallback chain, so availability matches the
    title the clue will actually use."""
    owned = owned_kinds(session, game.id, buyer.telegram_user_id)
    tokens = consumables.count(session, buyer.telegram_user_id, ConsumableKind.CLUE_TICKET)
    result = []
    for kind in _MENU_ORDER:
        if kind in owned and kind in TEXT_KINDS:
            continue
        if not _available(session, game, buyer, kind, lang):
            continue
        cost = price(session, game, buyer, kind)
        held = _screenshot_count(session, game, buyer) if kind is ClueKind.SCREENSHOT else 0
        result.append(
            Offer(kind, cost, tokens > 0 or buyer.currency >= cost, held, token=tokens > 0)
        )
    return result


def _malformed(session: Session, game: Game, request: PurchaseRequest) -> bool:
    """A request missing (or out of range on) the detail its kind needs; a
    tile must also be the round's tile once someone has chosen it, and a
    screenshot must not have been handed out in this game already (issue
    #446)."""
    if request.kind is ClueKind.TILE:
        index = request.tile_index
        if not isinstance(index, int) or not 0 <= index < TILE_GRID * TILE_GRID:
            return True
        chosen = round_tile(session, game.id)
        return chosen is not None and index != chosen
    if request.kind is ClueKind.SCREENSHOT:
        return not handouts.sellable(session, game.id, request.screenshot_url)
    return False


def _current_screenshot_count(session: Session, game: Game, buyer: Player) -> int:
    """Read purchases committed while this buyer waited for the game lock."""
    urls = select(CluePurchase.screenshot_url).where(
        CluePurchase.game_id == game.id,
        CluePurchase.player_id == buyer.telegram_user_id,
        CluePurchase.kind == ClueKind.SCREENSHOT,
        CluePurchase.screenshot_url.is_not(None),
    )
    return len(set(session.scalars(urls.with_for_update())))


def _not_sellable(
    session: Session, game: Game, buyer: Player, request: PurchaseRequest
) -> Refusal | None:
    """Why this clue can't be sold in this round, if it can't."""
    if request.expected_screenshots is not None and (
        _current_screenshot_count(session, game, buyer) != request.expected_screenshots
    ):
        return Refusal.NO_GAME
    if _malformed(session, game, request) or not _available(
        session, game, buyer, request.kind, request.lang
    ):
        return Refusal.UNAVAILABLE
    return None


def _refusal(
    session: Session, game: Game, buyer: Player, request: PurchaseRequest
) -> Refusal | None:
    if game.status != GameStatus.ACTIVE:
        return Refusal.NO_GAME
    if buyer.telegram_user_id == game.starter_id:
        return Refusal.SETTER
    if _already_owned(session, game, buyer, request):
        return Refusal.ALREADY_OWNED
    return _not_sellable(session, game, buyer, request)


def _detail(request: PurchaseRequest) -> dict[str, object]:
    """Log kwargs for a purchase line: the clue's kind, plus which
    tile/screenshot, both as a field and as `detail`, its text in the message."""
    fields: dict[str, object] = {"kind": request.kind.value, "detail": ""}
    if request.kind is ClueKind.TILE:
        fields.update(detail=f" (tile {request.tile_index})", tile=request.tile_index)
    elif request.kind is ClueKind.SCREENSHOT:
        origin = _SCREENSHOT_ORIGIN[request.screenshot_from_author]
        fields.update(
            detail=f" ({request.screenshot_url}, {origin})",
            screenshot_url=request.screenshot_url,
            from_author=request.screenshot_from_author,
        )
    return fields


def _pay_with_currency(
    session: Session, game: Game, buyer: Player, request: PurchaseRequest
) -> CluePurchase:
    quote = _quote(session, game, _base_price(session, game, buyer, request.kind))
    cost = quote.cost
    if request.expected_price is not None and request.expected_price != cost:
        raise ShopRefusedError(Refusal.PRICE_CHANGED)
    try:
        charge = wallet.debit(
            session,
            buyer,
            cost,
            wallet.LedgerEntry(CurrencyReason.CLUE_PURCHASE, game_id=game.id),
        )
    except wallet.InsufficientCurrencyError as error:
        logger.warning(
            "cannot afford the {kind} clue{detail} ({price} 💠)",
            price=cost,
            game_id=game.id,
            **_detail(request),
        )
        raise ShopRefusedError(Refusal.INSUFFICIENT) from error
    session.flush()  # charge.id for the purchase's transfer_id
    bought = CluePurchase(
        game_id=game.id,
        player_id=buyer.telegram_user_id,
        kind=request.kind,
        tile_index=request.tile_index,
        screenshot_url=request.screenshot_url,
        transfer_id=charge.id,
    )
    session.add(bought)
    session.flush()
    logger.info(
        "bought the {kind} clue{detail} for {price} 💠{discount} (purchase {purchase_id})",
        price=cost,
        purchase_id=bought.id,
        game_id=game.id,
        **_detail(request),
        **quote.log_fields(),
    )
    return bought


def purchase(session: Session, game: Game, buyer: Player, request: PurchaseRequest) -> CluePurchase:
    """Revalidate the selected clue and charge exactly the chosen payment method."""
    session.flush()
    session.refresh(
        game, attribute_names=["status", "hard_mode_clue_discount"], with_for_update=True
    )
    session.refresh(buyer, attribute_names=["currency"], with_for_update=True)
    refusal = _refusal(session, game, buyer, request)
    if refusal is not None:
        logger.warning(
            "refused the {kind} clue{detail}: {reason}",
            reason=refusal.value,
            game_id=game.id,
            **_detail(request),
        )
        raise ShopRefusedError(refusal)
    detail = _detail(request)
    letter = (
        reveal.roll(session, game, buyer, request.lang)
        if request.kind is ClueKind.RANDOM_LETTER
        else None
    )
    if request.use_ticket:
        bought = token_clues.pay(session, game, buyer, request, detail)
        if bought is None:
            raise ShopRefusedError(Refusal.NO_TICKET)
    else:
        bought = _pay_with_currency(session, game, buyer, request)
    bought.reveal = letter
    handouts.record(session, bought, request.screenshot_fingerprint, request.screenshot_original)
    events.emit(
        session,
        EventType.CLUE_PURCHASED,
        events.Involved(actor_id=buyer.telegram_user_id, game_id=game.id),
        kind=request.kind.value,
    )
    return bought


def purchase_of_kind(
    session: Session, game_id: int, player_id: int, kind: ClueKind
) -> CluePurchase | None:
    """The player's purchase of `kind` in the game, if they bought one."""
    stmt = select(CluePurchase).where(
        CluePurchase.game_id == game_id,
        CluePurchase.player_id == player_id,
        CluePurchase.kind == kind,
    )
    return session.scalars(stmt.with_for_update()).first()


def _shape_gained_letters(session: Session, shape: CluePurchase) -> bool:
    """Whether the buyer bought a letter after the shape was last shared, so
    it now shows more than the group saw."""
    newer_letter = (
        select(CluePurchase.id)
        .where(
            CluePurchase.game_id == shape.game_id,
            CluePurchase.player_id == shape.player_id,
            CluePurchase.kind.in_(_LETTER_KINDS),
            CluePurchase.created_at > shape.shared_at,
        )
        .limit(1)
    )
    return session.scalars(newer_letter).first() is not None


def mark_shared(session: Session, purchase_row: CluePurchase) -> bool:
    """Stamp the clue as shared with the group; False if it already was —
    except a title shape that gained a letter since, which may go again."""
    if purchase_row.shared_at is not None and not (
        purchase_row.kind == ClueKind.TITLE_SHAPE and _shape_gained_letters(session, purchase_row)
    ):
        return False
    purchase_row.shared_at = datetime.now(UTC)
    return True
