"""Telegram views for personal and shared rooms."""

from telegram.ext import Application, CallbackQueryHandler

from nani_pix_bot.commands.rooms import editor, personal, shared
from nani_pix_bot.commands.season_entries import SeasonEntry
from nani_pix_bot.services.rooms.integration import core_clubroom

PERSONAL_CALLBACKS = (
    CallbackQueryHandler(personal.room_callback, pattern=rf"^{editor.PREFIX}"),
    CallbackQueryHandler(personal.visitor_callback, pattern=r"^r27p:"),
)
SHARED_CALLBACKS = (CallbackQueryHandler(shared.clubroom_callback, pattern=rf"^{shared.PREFIX}"),)


def navigation_entry(
    opener, callbacks: tuple[CallbackQueryHandler, ...], *, in_game_topic: bool = False
) -> SeasonEntry | None:
    """Provide an entry for the permanent season navigation registry."""
    if core_clubroom() is None:
        return None
    return SeasonEntry(opener, callbacks, in_game_topic=in_game_topic)


def install(application: Application) -> None:
    """Bind the room stores to the application."""
    clubroom = core_clubroom()
    if clubroom is None:
        return
    application.bot_data["rooms"] = clubroom.rooms
    application.bot_data["clubroom"] = clubroom
