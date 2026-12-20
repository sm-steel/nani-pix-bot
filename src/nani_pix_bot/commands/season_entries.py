"""Registry for the permanent New Year destinations."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType

from sqlalchemy.orm import Session
from telegram import Message, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from nani_pix_bot.services import i18n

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
    message_only: bool = False


def optional_module(name: str) -> ModuleType | None:
    """Load an optional feature when its module is installed."""
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name and not (error.name and name.startswith(f"{error.name}.")):
            raise
        return None


def _trophy_label(session: Session, player_id: int, lang: str) -> str | None:
    cabinet = optional_module("nani_pix_bot.services.ny27_cabinet")
    if cabinet is None:
        return None
    key = cabinet.displayed(session, player_id, cabinet.TrophySlot.PROFILE)
    return i18n.t(f"trophies.name.{key}", lang) if key else None


def _reward_entry(name: str, module: ModuleType) -> SeasonEntry:
    async def open_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE, target: int) -> None:
        message = update.effective_message
        if isinstance(message, Message):
            await module.open_menu(message, context, target)

    callback = getattr(module, f"{name}_callback")
    handler = CallbackQueryHandler(callback, pattern=rf"^{module.PREFIX}")
    return SeasonEntry(open_rewards, (handler,), _trophy_label if name == "trophies" else None)


def _wrapped_entry(module: ModuleType) -> SeasonEntry:
    async def open_wrapped(
        update: Update, context: ContextTypes.DEFAULT_TYPE, _target: int
    ) -> None:
        await module.open_wrapped(update, context)

    return SeasonEntry(open_wrapped, message_only=True)


def _companion_label(session: Session, player_id: int, lang: str) -> str | None:
    display = optional_module("nani_pix_bot.services.ny27_social.display")
    if display is None or (companion := display.active(session, player_id)) is None:
        return None
    return i18n.t(f"social.pet.{companion.key}.name", lang)


def _social_entry(name: str, module: ModuleType) -> SeasonEntry:
    async def open_social(update: Update, context: ContextTypes.DEFAULT_TYPE, target: int) -> None:
        message = update.effective_message
        if isinstance(message, Message):
            await module.open_menu(message, context, target, name)

    if name == "friends":
        return SeasonEntry(open_social)
    handler = CallbackQueryHandler(module.callback, pattern=rf"^{module.PREFIX}")
    return SeasonEntry(open_social, (handler,), _companion_label)


def _entry(name: str, module: ModuleType) -> SeasonEntry | None:
    entry = getattr(module, "season_entry", None)
    if entry is not None:
        if not isinstance(entry, SeasonEntry):
            raise TypeError(f"{module.__name__}.season_entry must be a SeasonEntry")
        return entry
    if name in {"gifts", "trophies"}:
        return _reward_entry(name, module)
    if name == "wrapped":
        return _wrapped_entry(module)
    return None


def load() -> dict[str, SeasonEntry]:
    """Load feature exports and adapt standalone menus to shared navigation."""
    loaded = {}
    for name in DESTINATIONS:
        module_name = f"nani_pix_bot.commands.{name}"
        if (module := optional_module(module_name)) is not None and (
            entry := _entry(name, module)
        ) is not None:
            loaded[name] = entry
    if {"companions", "friends"} - loaded.keys() and (
        social := optional_module("nani_pix_bot.commands.social")
    ) is not None:
        for name in ("companions", "friends"):
            loaded.setdefault(name, _social_entry(name, social))
    return loaded


def entries(context: ContextTypes.DEFAULT_TYPE) -> Mapping[str, SeasonEntry]:
    """Return the destinations wired into this application."""
    return context.bot_data.get("season_entries", {})
