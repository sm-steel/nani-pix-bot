"""Validate clue selections and offer explicit payment choices."""

from dataclasses import dataclass, replace

from loguru import logger
from sqlalchemy.orm import Session
from telegram import CallbackQuery, InlineKeyboardMarkup, Message, User
from telegram.error import BadRequest, TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.commands.helpers.membership import is_group_member
from nani_pix_bot.commands.shop import images, tile_grid
from nani_pix_bot.commands.shop.keyboards import (
    SHOP_BACK_PREFIX,
    payment_keyboard,
    tile_keyboard,
)
from nani_pix_bot.commands.shop.menu import render_shop
from nani_pix_bot.db import session_scope
from nani_pix_bot.models.enums import ClueKind, ConsumableKind
from nani_pix_bot.services import i18n, players, settings
from nani_pix_bot.services.clues import shop, tiles
from nani_pix_bot.services.clues.shop import (
    PurchaseRequest,
    Refusal,
    ShopRefusedError,
)
from nani_pix_bot.services.cosmetics import consumables


@dataclass(frozen=True)
class BuyTap:
    """A selected clue with the price and state shown to its buyer."""

    query: CallbackQuery
    user: User
    game_id: int
    kind: ClueKind
    tile_index: int | None = None
    screenshot_count: int | None = None
    expected_price: int | None = None
    use_ticket: bool = False

    def request(self, lang: str) -> PurchaseRequest:
        """Build a request for the quoted clue and explicit payment method."""
        return PurchaseRequest(
            self.kind,
            tile_index=self.tile_index,
            use_ticket=self.use_ticket,
            expected_price=self.expected_price,
            expected_screenshots=self.screenshot_count,
            lang=lang,
        )


async def route_back(context: ContextTypes.DEFAULT_TYPE, query: CallbackQuery, user: User) -> bool:
    try:
        game_id = int((query.data or "").removeprefix(SHOP_BACK_PREFIX))
    except ValueError:
        return False
    if not await member_ok(context, query, user):
        return True
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        game = shop.active_game_for(session, game_id)
        buyer = players.get_or_create_player(session, user.id, username=user.username)
        if game is None:
            text, markup = i18n.t("shop.stale", lang), None
        elif game.starter_id == user.id:
            text, markup = i18n.t("shop.setter", lang), None
        else:
            text, markup = render_shop(session, game, buyer, lang)
    await _edit_shop(query, text, markup)
    return True


async def _edit_shop(query: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None) -> None:
    try:
        if isinstance(query.message, Message) and query.message.photo:
            await query.edit_message_caption(caption=text, reply_markup=markup)
        else:
            await query.edit_message_text(text, reply_markup=markup)
    except BadRequest as error:
        if "not modified" not in str(error).lower():
            logger.warning("could not update the shop view: {error}", error=error)
    except TelegramError:
        logger.opt(exception=True).warning("could not update the shop view")
    await query.answer()


def _language(context: ContextTypes.DEFAULT_TYPE) -> str:
    with session_scope(context.bot_data["session_factory"]) as session:
        return settings.get_language(session)


async def member_ok(context: ContextTypes.DEFAULT_TYPE, query: CallbackQuery, user: User) -> bool:
    if await is_group_member(context.bot, context.bot_data["group_chat_id"], user.id):
        return True
    logger.warning("shop purchase refused: not a group member")
    await query.answer(i18n.t("dm_start.not_a_member", _language(context)), show_alert=True)
    return False


async def alert_refusal(
    context: ContextTypes.DEFAULT_TYPE, tap: BuyTap, refused: ShopRefusedError
) -> None:
    text = _refusal_text(context.bot_data["session_factory"], tap, refused.refusal)
    await tap.query.answer(text, show_alert=True)


def require_fresh(session: Session, tap: BuyTap) -> None:
    """A screenshot button remembers how many the buyer owned when the
    menu was drawn; if that changed (a double tap, an older menu), refuse
    as stale rather than charge the escalated price unawares."""
    if tap.screenshot_count is None:
        return
    owned = len(shop.owned_screenshot_urls(session, tap.game_id, tap.user.id))
    if owned != tap.screenshot_count:
        logger.warning(
            "stale screenshot button: menu saw {menu_count}, owns {count}",
            menu_count=tap.screenshot_count,
            count=owned,
            game_id=tap.game_id,
        )
        raise ShopRefusedError(Refusal.NO_GAME)  # answered with shop.stale


def _refusal_text(session_factory, tap: BuyTap, refusal: Refusal) -> str:
    with session_scope(session_factory) as session:
        lang = settings.get_language(session)
        if refusal is Refusal.NO_GAME:
            return i18n.t("shop.stale", lang)
        buyer = players.get_or_create_player(session, tap.user.id, username=tap.user.username)
        return i18n.t(f"shop.refusal.{refusal.value}", lang, balance=buyer.currency)


def _selection_details(session: Session, tap: BuyTap) -> tuple[BuyTap, int, bool]:
    require_fresh(session, tap)
    tickets = consumables.count(session, tap.user.id, ConsumableKind.CLUE_TICKET)
    if tap.kind is not ClueKind.TILE:
        return tap, tickets, False
    chosen = tiles.round_tile(session, tap.game_id)
    if tap.tile_index is not None:
        if chosen is not None and chosen != tap.tile_index:
            raise ShopRefusedError(Refusal.UNAVAILABLE)
        return tap, tickets, False
    return replace(tap, tile_index=chosen), tickets, chosen is None


async def prepare(
    context: ContextTypes.DEFAULT_TYPE, tap: BuyTap, *, choose_payment: bool
) -> BuyTap | None:
    """Open the grid or payment options when needed. Otherwise buy for pixels."""
    try:
        with session_scope(context.bot_data["session_factory"]) as session:
            tap, tickets, needs_grid = _selection_details(session, tap)
            choose_payment = choose_payment or tickets > 0
            if not choose_payment and not needs_grid:
                return tap
            game, lang, offer = images.offered_game(session, tap.user, tap.game_id, tap.kind)
            preview = images.render_tile_clue(session, game, None) if needs_grid else None
    except ShopRefusedError as refused:
        await alert_refusal(context, tap, refused)
        return None
    if preview is not None:
        if not choose_payment and tap.expected_price != offer.price:
            await alert_refusal(context, tap, ShopRefusedError(Refusal.PRICE_CHANGED))
        else:
            await tile_grid.open_grid(
                context,
                tap,
                lang,
                tile_keyboard(tap.game_id, offer.price, choose_payment=choose_payment),
                preview,
            )
    else:
        name = i18n.t(f"shop.item_name.{tap.kind.value}", lang)
        markup = payment_keyboard(tap.game_id, offer, tickets, lang, tile_index=tap.tile_index)
        await _edit_shop(tap.query, i18n.t("shop.payment_prompt", lang, name=name), markup)
    return None
