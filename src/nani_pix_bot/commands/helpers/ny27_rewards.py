"""Private menu entry, pagination and media fallback for New Year rewards."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes
from telegram.helpers import create_deep_linked_url

from nani_pix_bot.commands.helpers.membership import is_group_member
from nani_pix_bot.commands.helpers.scoping import is_game_topic, is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import settings
from nani_pix_bot.services.cosmetics.looks import SEASON_ART_DIR
from nani_pix_bot.services.i18n import t
from nani_pix_bot.services.ny27_gift_art import numbered_ornament
from nani_pix_bot.services.ny27_gifts import RUN_ID

PAGE_SIZE = 8
_MAX_ID = 2**63 - 1
Button = InlineKeyboardButton


@dataclass(frozen=True)
class Reply:
    """A complete text or illustrated reward screen."""

    text: str
    rows: tuple[tuple[Button, ...], ...] = ()
    art: str | None = None
    ornament_serial: int | None = None


def button(label: str, data: str) -> InlineKeyboardButton:
    """Create a reward menu callback button."""
    return InlineKeyboardButton(label, callback_data=data)


def number(raw: str) -> int:
    """Parse a bounded decimal callback argument."""
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
        return 0
    value = int(raw)
    return value if value <= _MAX_ID else 0


def pager(total: int, page: int, prefix: str) -> tuple[InlineKeyboardButton, ...]:
    """Add previous and next buttons for the current page."""
    return tuple(
        button(label, f"{prefix}{target}")
        for label, target in (("◀", page - 1), ("▶", page + 1))
        if target >= 0 and target * PAGE_SIZE < total
    )


def _read_art(path: Path, serial: int | None) -> bytes | None:
    try:
        if serial is None:
            return path.read_bytes()
        with numbered_ornament(path, serial) as image, BytesIO() as data:
            image.save(data, format="PNG")
            return data.getvalue()
    except OSError:
        logger.debug("reward artwork is unavailable at {path}", path=path)
        return None


async def deliver(message: Message, reply: Reply) -> None:
    """Send an illustration if available, with a text fallback."""
    markup = InlineKeyboardMarkup(reply.rows) if reply.rows else None
    art = (
        None
        if reply.art is None
        else _read_art(SEASON_ART_DIR / RUN_ID / reply.art, reply.ornament_serial)
    )
    if art is not None:
        try:
            await message.reply_photo(photo=art, caption=reply.text, reply_markup=markup)
            return
        except TelegramError:
            logger.opt(exception=True).warning("could not send New Year reward artwork")
    await message.reply_text(reply.text, reply_markup=markup)


async def member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Check that the current player is in the configured group."""
    user = update.effective_user
    return user is not None and await is_group_member(
        context.bot,
        context.bot_data["group_chat_id"],
        user.id,
    )


async def open_privately(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    destination: str,
) -> bool:
    """Accept private members or offer the private entry from the game topic."""
    message = update.effective_message
    if message is None or update.effective_user is None:
        return False
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
    if is_private_chat(update):
        if await member(update, context):
            return True
        logger.warning("refused private reward menu {destination}", destination=destination)
        await message.reply_text(t("dm_start.not_a_member", lang))
    elif is_game_topic(
        update,
        group_chat_id=context.bot_data["group_chat_id"],
        game_topic_id=context.bot_data["game_topic_id"],
    ):
        username = context.bot_data.get("bot_username")
        markup = None
        if username:
            url = create_deep_linked_url(username, destination)
            link = InlineKeyboardButton(t("ny27.open_dm", lang), url=url)
            markup = InlineKeyboardMarkup([[link]])
        logger.info("offered private reward menu {destination}", destination=destination)
        await message.reply_text(t("ny27.open_dm", lang), reply_markup=markup)
    return False
