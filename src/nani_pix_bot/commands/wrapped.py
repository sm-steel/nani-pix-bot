"""Send the calling member their annual recap in DM."""

import asyncio
from datetime import UTC, datetime

from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands import finale_archive
from nani_pix_bot.commands.achievements.common import outsider_refusal
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.cards.wrapped import compose_wrapped
from nani_pix_bot.services.seasons.finale import archived_season, snapshot_for_player
from nani_pix_bot.services.wrapped import load_wrapped

DEEP_LINK = "wrapped"


async def wrapped_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reply with the requesting member's recap in their private chat."""
    await open_wrapped(update, context, has_args=bool(context.args))


async def open_wrapped(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, has_args: bool = False
) -> None:
    """Open the private recap from the command or its Telegram deep link."""
    message = update.message
    user = update.effective_user
    if message is None or user is None or not is_private_chat(update):
        return
    refusal = await outsider_refusal(context, user.id, "/wrapped")
    if refusal is not None:
        await message.reply_text(refusal)
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        recap = None if has_args else load_wrapped(session, user.id, now=datetime.now(UTC))
        season = archived_season(session) if recap is not None else None
        has_postcard = (
            season is not None and snapshot_for_player(session, season.id, user.id) is not None
        )
    if recap is None:
        logger.warning("/wrapped refused: unexpected arguments")
        await message.reply_text(i18n.t("wrapped.self_only", lang))
        return
    name = f"@{user.username}" if user.username else user.full_name
    photo, caption = await asyncio.to_thread(compose_wrapped, recap, name, lang)
    keyboard = finale_archive.wrapped_links(
        season.id if season else None, user.id, lang, has_postcard=has_postcard
    )
    await message.reply_photo(photo=photo, caption=caption, reply_markup=keyboard)
    logger.info("opened their private annual recap")
