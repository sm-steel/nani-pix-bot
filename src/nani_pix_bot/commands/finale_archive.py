"""Private access to the frozen New Year postcard and archive destinations."""

import asyncio
import re
from dataclasses import dataclass
from importlib import import_module
from importlib.util import find_spec

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.error import Forbidden
from telegram.ext import ContextTypes

from nani_pix_bot.commands.achievements.common import outsider_refusal
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.cards.finale_assets import render_frozen_postcard
from nani_pix_bot.services.seasons import finale

PREFIX = "nyf:"
_DESTINATIONS = {
    "marathon": "newyear_archive",
    "album": "newyear_archive",
    "trophies": "social",
    "friends": "social",
    "clubroom": "rooms.shared",
}
_CALLBACK = re.compile(r"nyf:([0-9]{1,19}):([0-9]{1,10}):([a-z]+)")


@dataclass(frozen=True)
class _Page:
    owner: int
    season: int
    view: str

    def button(self, view: str, lang: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            i18n.t(f"finale.{view}", lang),
            callback_data=f"{PREFIX}{self.owner}:{self.season}:{view}",
        )


def wrapped_links(
    season_id: int | None, owner: int, lang: str, *, has_postcard: bool
) -> InlineKeyboardMarkup | None:
    """Offer the archive from Wrapped after the season has finalized."""
    if season_id is None:
        return None
    page = _Page(owner, season_id, "archive")
    buttons = [page.button("archive", lang)]
    if has_postcard:
        buttons.append(page.button("postcard", lang))
    return InlineKeyboardMarkup([buttons])


def _available(view: str) -> bool:
    module = _DESTINATIONS.get(view)
    if module is None:
        return False
    # Look up the public command module first. Its rooms package exists with it.
    public = "clubroom" if view == "clubroom" else module
    package = f"nani_pix_bot.commands.{public}"
    if find_spec(package) is None:
        return False
    return module != "social" or view in import_module(package).DESTINATIONS


async def _destination(message: Message, context: ContextTypes.DEFAULT_TYPE, page: _Page) -> None:
    module = import_module(f"nani_pix_bot.commands.{_DESTINATIONS[page.view]}")
    if page.view in ("marathon", "album"):
        await module.open_archive(
            message, context, page.owner, module.Destination(page.view, season=page.season)
        )
    elif page.view == "clubroom":
        await module.show_clubroom(message, context, page.owner)
    else:
        await module.open_menu(message, context, page.owner, page.view)


def _archive_rows(
    context: ContextTypes.DEFAULT_TYPE, page: _Page, lang: str, *, has_postcard: bool
) -> list[list[InlineKeyboardButton]]:
    direct = [view for view in _DESTINATIONS if _available(view)]
    buttons = [page.button(view, lang) for view in direct]
    if has_postcard:
        buttons.insert(0, page.button("postcard", lang))
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    offered = context.bot_data.get("season_entries", {})
    collections = [
        view for view in ("trophies", "friends") if view in offered and view not in direct
    ]
    if collections:
        links = import_module("nani_pix_bot.commands.season_links")
        rows.extend(links.Navigation(page.owner, private=True).rows(context, collections, lang))
    return rows


async def _show(
    message: Message, context: ContextTypes.DEFAULT_TYPE, page: _Page, lang: str
) -> None:
    with session_scope(context.bot_data["session_factory"]) as session:
        row = finale.archived_season(session)
        if row is None or row.id != page.season:
            row = None
        data = finale.snapshot_for_player(session, page.season, page.owner) if row else None
    if row is None:
        await message.reply_text(i18n.t("finale.unavailable", lang))
    elif page.view == "archive":
        rows = _archive_rows(context, page, lang, has_postcard=data is not None)
        keyboard = InlineKeyboardMarkup(rows) if rows else None
        await message.reply_text(i18n.t("finale.archive", lang), reply_markup=keyboard)
    elif page.view == "postcard" and data is not None:
        photo, caption = await asyncio.to_thread(render_frozen_postcard, data, lang)
        await message.reply_photo(photo=photo, caption=caption)
    elif _available(page.view):
        await _destination(message, context, page)
    else:
        await message.reply_text(i18n.t("finale.unavailable", lang))


async def archive_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Allow only the private button's owner to open their frozen archive."""
    query = update.callback_query
    if query is None:
        return
    with session_scope(context.bot_data["session_factory"]) as session:
        lang = settings.get_language(session)
    match = _CALLBACK.fullmatch(query.data or "")
    if (
        not is_private_chat(update)
        or not isinstance(query.message, Message)
        or match is None
        or int(match[1]) != query.from_user.id
    ):
        logger.warning("refused an inaccessible or foreign finale archive tap")
        await query.answer(i18n.t("finale.unavailable", lang), show_alert=True)
        return
    refusal = await outsider_refusal(context, query.from_user.id, "finale archive")
    await query.answer(text=refusal, show_alert=refusal is not None)
    if refusal is not None:
        return
    page = _Page(query.from_user.id, int(match[2]), match[3])
    try:
        await _show(query.message, context, page, lang)
    except Forbidden:
        logger.warning("finale archive DM unavailable", season_id=page.season)
        return
    logger.info("opened finale archive view {view}", view=page.view, season_id=page.season)
