"""Shared clubroom destination for the season navigation registry."""

from telegram import Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands.rooms import SHARED_CALLBACKS, navigation_entry, shared

__all__ = ["season_entry"]


async def _open(update: Update, context: ContextTypes.DEFAULT_TYPE, viewer_id: int) -> None:
    if isinstance(message := update.effective_message, Message):
        await shared.show_clubroom(message, context, viewer_id)


season_entry = navigation_entry(_open, SHARED_CALLBACKS, in_game_topic=True)
