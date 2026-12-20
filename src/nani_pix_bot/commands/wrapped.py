"""Send the calling member their annual recap in DM."""

import asyncio
from datetime import UTC, datetime

from loguru import logger
from telegram import Message, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from nani_pix_bot.commands import finale_archive
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.commands.season_entries import SeasonEntry
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import settings
from nani_pix_bot.services.cards.wrapped import compose_wrapped
from nani_pix_bot.services.seasons.finale import archived_season, snapshot_for_player
from nani_pix_bot.services.wrapped import load_wrapped


async def open_wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE, target_id: int) -> None:
    """Open the member's recap from private season navigation."""
    message = update.effective_message
    user = update.effective_user
    if not isinstance(message, Message) or user is None or user.id != target_id:
        return
    if not is_private_chat(update):
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
        recap = load_wrapped(session, user.id, now=datetime.now(UTC))
        season = archived_season(session)
        has_postcard = (
            season is not None and snapshot_for_player(session, season.id, user.id) is not None
        )
    name = f"@{user.username}" if user.username else user.full_name
    photo, caption = await asyncio.to_thread(compose_wrapped, recap, name, lang)
    keyboard = finale_archive.wrapped_links(
        context, season.id if season else None, user.id, lang, has_postcard=has_postcard
    )
    await message.reply_photo(photo=photo, caption=caption, reply_markup=keyboard)
    logger.info("opened their private annual recap")


season_entry = SeasonEntry(
    open_wrapped,
    callbacks=(
        CallbackQueryHandler(finale_archive.archive_callback, pattern=rf"^{finale_archive.PREFIX}"),
    ),
)
