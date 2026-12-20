"""Deep links and seasonal navigation entries for the New Year archive."""

import re
from importlib import import_module
from importlib.util import find_spec

from telegram import Message, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.commands.newyear_archive import (
    PREFIX,
    VISITOR_PAYLOAD,
    Destination,
    archive_callback,
    open_archive,
)

_EPISODE_PAYLOAD = re.compile(r"ny_e_([0-9]{1,10})_([1-9])")


async def open_deep_link(message: Message, context: ContextTypes.DEFAULT_TYPE, viewer: int) -> bool:
    """Open an archive destination when /start carries a New Year payload."""
    if len(context.args or ()) != 1:
        return False
    payload = (context.args or [""])[0]
    if payload in ("ny_album", "ny_marathon"):
        await open_archive(message, context, viewer, Destination(payload.removeprefix("ny_")))
        return True
    visitor = VISITOR_PAYLOAD.fullmatch(payload)
    if visitor is not None:
        await open_archive(message, context, viewer, Destination("album", owner=visitor[1]))
        return True
    episode = _EPISODE_PAYLOAD.fullmatch(payload)
    if episode is not None and 0 < int(episode[1]) < 2**31:
        await open_archive(
            message, context, viewer, Destination("episode", int(episode[1]), int(episode[2]))
        )
        return True
    return False


def navigation_entry(kind: str):
    """Provide an opener and shared callback to the season navigation registry."""
    module = "nani_pix_bot.commands.season_entries"
    if find_spec(module) is None:
        return None

    async def open_entry(update: Update, context: ContextTypes.DEFAULT_TYPE, owner: int) -> None:
        message, user = update.effective_message, update.effective_user
        if message is not None and user is not None and is_private_chat(update):
            await open_archive(message, context, user.id, Destination(kind, owner=owner))

    callbacks = (CallbackQueryHandler(archive_callback, pattern=rf"^{PREFIX}"),)
    return import_module(module).SeasonEntry(open_entry, callbacks if kind == "marathon" else ())
