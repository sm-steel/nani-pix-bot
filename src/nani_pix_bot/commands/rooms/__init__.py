"""Telegram views for personal and shared rooms."""

from importlib import import_module
from importlib.util import find_spec

from telegram.ext import Application, CallbackQueryHandler, CommandHandler

from nani_pix_bot.commands.rooms import editor, personal, shared
from nani_pix_bot.services.rooms.integration import core_clubroom

_NAV = "nani_pix_bot.commands.season_entries"
PERSONAL_CALLBACKS = (
    CallbackQueryHandler(personal.room_callback, pattern=rf"^{editor.PREFIX}"),
    CallbackQueryHandler(personal.visitor_callback, pattern=r"^r27p:"),
)
SHARED_CALLBACKS = (CallbackQueryHandler(shared.clubroom_callback, pattern=rf"^{shared.PREFIX}"),)


def navigation_entry(opener, callbacks: tuple[CallbackQueryHandler, ...]):
    """Provide an entry for the permanent season navigation registry."""
    if core_clubroom() is None or find_spec(_NAV) is None:
        return None
    return import_module(_NAV).SeasonEntry(opener, callbacks)


def install(application: Application) -> None:
    """Register room commands once their core persistence is present."""
    clubroom = core_clubroom()
    if clubroom is None:
        return
    application.bot_data["rooms"] = clubroom.rooms
    application.bot_data["clubroom"] = clubroom
    if find_spec(_NAV) is not None:
        return
    application.add_handler(CommandHandler("room", personal.room_command))
    application.add_handler(CommandHandler("clubroom", shared.clubroom_command))
    application.add_handlers([*PERSONAL_CALLBACKS, *SHARED_CALLBACKS])
