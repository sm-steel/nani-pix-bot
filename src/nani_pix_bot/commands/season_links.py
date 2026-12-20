"""Telegram button and payload formats for the permanent season destinations."""

from collections.abc import Sequence
from dataclasses import dataclass

from telegram import InlineKeyboardButton
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import dm_link
from nani_pix_bot.commands.helpers.ids import MAX_ID
from nani_pix_bot.commands.season_entries import DESTINATIONS, entries
from nani_pix_bot.services import i18n

START_PREFIX = "ny27_"
CALLBACK_PREFIX = "ny27:"
PLAYER_TARGETS = frozenset({"album", "room"})
PROFILE_DESTINATIONS = ("room", "companions", "trophies", "marathon", "clubroom")
INVENTORY_DESTINATIONS = ("album", "friends", "gifts", "wrapped")


def player_id(raw: str) -> int | None:
    """Parse a positive player ID in the database's integer range."""
    if len(raw) > 19 or not (raw.isascii() and raw.isdecimal()):
        return None
    value = int(raw)
    return value if 0 < value <= MAX_ID else None


def route(parts: list[str], viewer_id: int) -> tuple[str, int] | None:
    """Resolve a season destination and its target from a link or callback."""
    name, *rest = parts
    if name not in DESTINATIONS:
        return None
    if not rest:
        return name, viewer_id
    if name in PLAYER_TARGETS and len(rest) == 1 and (target := player_id(rest[0])) is not None:
        return name, target
    return None


def dm_button(
    context: ContextTypes.DEFAULT_TYPE, name: str, lang: str, target_id: int | None
) -> InlineKeyboardButton | None:
    """Link to a destination in DM when the bot username is known."""
    suffix = f"_{target_id}" if target_id is not None else ""
    url = dm_link(context, f"{START_PREFIX}{name}{suffix}")
    return InlineKeyboardButton(i18n.t(f"season_nav.button.{name}", lang), url=url) if url else None


@dataclass(frozen=True)
class Navigation:
    """Whose navigation buttons to show and where they can be used."""

    viewer_id: int
    private: bool
    room_owner_id: int | None = None

    def _button(
        self, context: ContextTypes.DEFAULT_TYPE, name: str, lang: str
    ) -> InlineKeyboardButton | None:
        visiting = name == "room" and self.room_owner_id != self.viewer_id
        target = self.room_owner_id if visiting else None
        if not self.private:
            return dm_button(context, name, lang, target)
        suffix = f":{target}" if target is not None else ""
        data = f"{CALLBACK_PREFIX}{self.viewer_id}:{name}{suffix}"
        return InlineKeyboardButton(i18n.t(f"season_nav.button.{name}", lang), callback_data=data)

    def rows(
        self, context: ContextTypes.DEFAULT_TYPE, names: Sequence[str], lang: str
    ) -> list[list[InlineKeyboardButton]]:
        """Build rows of buttons for wired destinations."""
        offered = entries(context)
        buttons = [
            button
            for name in names
            if name in offered and (button := self._button(context, name, lang)) is not None
        ]
        return [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
