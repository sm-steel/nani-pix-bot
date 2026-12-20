"""Registry for the permanent New Year destinations."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from importlib import import_module

from sqlalchemy.orm import Session
from telegram import Update
from telegram.ext import CallbackQueryHandler, ContextTypes

DESTINATIONS = (
    "marathon",
    "album",
    "companions",
    "room",
    "clubroom",
    "friends",
    "trophies",
    "gifts",
    "wrapped",
)


@dataclass(frozen=True)
class SeasonEntry:
    """A feature opener, its callback handlers and optional profile showcase label.

    The opener receives a checked member and a resolved player ID. Use
    update.effective_message for commands, deep links and navigation taps.
    Navigation taps are already answered before the opener runs. Feature
    callbacks must check membership, ownership and current state.
    """

    open: Callable[[Update, ContextTypes.DEFAULT_TYPE, int], Awaitable[None]]
    callbacks: tuple[CallbackQueryHandler, ...] = ()
    profile_label: Callable[[Session, int, str], str | None] | None = None


def load() -> dict[str, SeasonEntry]:
    """Load each feature that exports a season_entry."""
    loaded = {}
    for name in DESTINATIONS:
        module_name = f"nani_pix_bot.commands.{name}"
        try:
            module = import_module(module_name)
        except ModuleNotFoundError as error:
            if error.name != module_name:
                raise
            continue
        entry = getattr(module, "season_entry", None)
        if entry is None:
            continue
        if not isinstance(entry, SeasonEntry):
            raise TypeError(f"{module_name}.season_entry must be a SeasonEntry")
        loaded[name] = entry
    return loaded


def entries(context: ContextTypes.DEFAULT_TYPE) -> Mapping[str, SeasonEntry]:
    """Return the destinations wired into this application."""
    return context.bot_data.get("season_entries", {})
