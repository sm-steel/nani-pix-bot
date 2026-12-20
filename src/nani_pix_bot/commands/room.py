"""Personal room destination for the season navigation registry."""

from telegram import Message, Update
from telegram.ext import ContextTypes

from nani_pix_bot.commands.rooms import PERSONAL_CALLBACKS, navigation_entry, personal

__all__ = ["season_entry"]


async def _open(update: Update, context: ContextTypes.DEFAULT_TYPE, owner_id: int) -> None:
    message, viewer = update.effective_message, update.effective_user
    if isinstance(message, Message) and viewer is not None:
        await personal.show_room(message, context, viewer, owner_id)


season_entry = navigation_entry(_open, PERSONAL_CALLBACKS)
