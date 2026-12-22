"""The shop's tile-grid message: shown to the round's first tile buyer, taken
down once the tile is chosen."""

from typing import TYPE_CHECKING

from loguru import logger
from telegram import CallbackQuery, InlineKeyboardMarkup
from telegram.error import BadRequest, TelegramError
from telegram.ext import ContextTypes

from nani_pix_bot.services import i18n

if TYPE_CHECKING:
    from nani_pix_bot.commands.shop.selection import BuyTap


async def open_grid(
    context: ContextTypes.DEFAULT_TYPE,
    tap: "BuyTap",
    lang: str,
    markup: InlineKeyboardMarkup,
    preview: bytes,
) -> None:
    """Show the numbered screenshot before charging for a tile."""
    try:
        await context.bot.send_photo(
            chat_id=tap.user.id,
            photo=preview,
            caption=i18n.t("shop.tile_pick", lang),
            reply_markup=markup,
            read_timeout=30,
        )
    except TelegramError:
        logger.exception("could not DM the tile grid", game_id=tap.game_id)
        await tap.query.answer(i18n.t("shop.tile_preview_failed", lang), show_alert=True)
        return
    logger.info("opened the tile grid to pick the round's tile", game_id=tap.game_id)
    await tap.query.answer()


async def clear_grid(query: CallbackQuery) -> None:
    """Take the buttons off the grid message the buyer tapped: the round's
    tile is chosen, so its other cells are no longer valid."""
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except BadRequest as error:
        if "not modified" not in str(error).lower():
            logger.warning("could not clear the tile grid: {error}", error=error)
    except TelegramError:
        logger.opt(exception=True).warning("could not clear the tile grid")
