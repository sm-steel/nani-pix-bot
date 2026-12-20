"""Private access to the frozen New Year postcard and archive destinations."""

import asyncio
import re
from dataclasses import dataclass

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.error import Forbidden
from telegram.ext import ContextTypes

from nani_pix_bot.commands import newyear_archive, social, trophies
from nani_pix_bot.commands.achievements.common import outsider_refusal
from nani_pix_bot.commands.helpers.scoping import is_private_chat
from nani_pix_bot.commands.rooms import shared
from nani_pix_bot.db import session_scope
from nani_pix_bot.services import i18n, settings
from nani_pix_bot.services.cards.finale_assets import render_frozen_postcard
from nani_pix_bot.services.seasons import finale

PREFIX = "nyf:"
_DESTINATIONS = ("marathon", "album", "trophies", "friends", "clubroom")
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


async def _destination(message: Message, context: ContextTypes.DEFAULT_TYPE, page: _Page) -> None:
    if page.view in ("marathon", "album"):
        await newyear_archive.open_archive(
            message, context, page.owner, newyear_archive.Destination(page.view, season=page.season)
        )
    elif page.view == "clubroom":
        await shared.show_clubroom(message, context, page.owner)
    elif page.view == "trophies":
        await trophies.open_menu(message, context, page.owner)
    else:
        await social.open_menu(message, context, page.owner, "friends")


def _archive_rows(
    page: _Page, lang: str, *, has_postcard: bool
) -> list[list[InlineKeyboardButton]]:
    buttons = [page.button(view, lang) for view in _DESTINATIONS]
    if has_postcard:
        buttons.insert(0, page.button("postcard", lang))
    return [buttons[i : i + 2] for i in range(0, len(buttons), 2)]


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
        rows = _archive_rows(page, lang, has_postcard=data is not None)
        keyboard = InlineKeyboardMarkup(rows)
        await message.reply_text(i18n.t("finale.archive", lang), reply_markup=keyboard)
    elif page.view == "postcard" and data is not None:
        photo, caption = await asyncio.to_thread(render_frozen_postcard, data, lang)
        await message.reply_photo(photo=photo, caption=caption)
    elif page.view in _DESTINATIONS:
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
